"""Archive a published client build: find it in Patchsieve, extract chosen files from the CDN, upload them.

A build is archived under ``<channel>/<patch>/<revision>/`` with a
``release.json`` written last, so a build whose release.json exists is
complete and gets skipped. Every version set is checked, so a build is
archived from whichever region it reaches first, and an ``archive.lock``
object keeps overlapping runs from archiving the same build twice. Given a capture destination, the extract is also
converted to a CDragon-shaped capture there, for the reference table loader, and compared with the channel's previous
capture: the differences go in ``changes.json`` beside ``release.json``, and a summary on the capture's metadata.
With an icon folder too, the icons the capture names are decoded and saved there first.
A build that starts a new patch or changes the game data is then announced, given somewhere to announce it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
import time
from datetime import datetime, timedelta, timezone

from tft_set_info_tools.riotcdn.changes import CHANGES, change_metadata, compare_with_previous
from tft_set_info_tools.riotcdn.manifest import parse_manifest
from tft_set_info_tools.riotcdn.remote import BundleFetcher, ManifestOpener, cdn_from_manifest_url

logger = logging.getLogger(__name__)

SIEVE_URL = ("https://sieve.services.riotcdn.net/api/v1/products/{product}/version-sets/{version_set}"
             "?q[artifact_type_id]=client&q[platform]=windows&q[published]=true")
PRODUCT = "teamfighttactics"
MARKER = "release.json"
LOCK = "archive.lock"
LOCK_TTL = timedelta(minutes=45)
"""A lock older than this is from a run that died (the job times out at 30 minutes)."""
RETRY_DELAYS = (2, 5, 10)
STRINGS = "strings.en-US.json"

PLUGINS = (
    "Set_{set}", "Carousel_Set{set}", "Carousel_Shared", "Set_Shared", "Item_Shared", "Augment_Shared",
    "Loot_Shared", "Mode_Shared", "Mode_Match", "UI_Shared", "UI_Traits", "UI_ItemTooltips",
)
PAKS = "TFT/Content/Paks"
LOCALE_PATTERN = "*/en-US/*.locres"
EXCLUDE = ("*/Audio/*.ubulk",)
STRING_TABLES = (
    "TFT/Content/Localization/Game/en-US/Game.locres",
    "TFT/Content/Localization/Game_locchunk1/en-US/Game_locchunk1.locres",
)

_SET_RE = re.compile(r"\ASet(\d+)\Z")
_STREAM_RE = re.compile(r"\Arls-(\d+)\.(\d+)")


@dataclass(frozen=True)
class Release:
    id: str
    version_set: str
    revision: str
    manifest_url: str
    stream: str | None = None
    artifact_version_id: str | None = None
    set_number: int | None = None

    @property
    def channel(self) -> str:
        return self.version_set.partition("-")[0]

    @property
    def patch(self) -> str:
        match = _STREAM_RE.match(self.stream or "")
        return f"{match[1]}.{match[2]}" if match else "unknown"

    @property
    def prefix(self) -> str:
        return f"{self.channel}/{self.patch}/{self.revision}"


@dataclass(frozen=True)
class Selection:
    """Which entries to extract from one container."""

    container: str
    include: tuple[str, ...]
    exclude: tuple[str, ...] = ()


def _label(labels: dict, name: str) -> str | None:
    value = labels.get(name)
    if isinstance(value, dict):
        value = value.get("values")
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value) if value is not None else None


def parse_release(payload: dict, version_set: str) -> Release:
    releases = payload.get("releases") or []
    if len(releases) != 1:
        raise ValueError(f"expected one release for {version_set}, got {len(releases)}")
    release = releases[0].get("release") or {}
    labels = release.get("labels") or {}
    url = (releases[0].get("download") or {}).get("url")
    revision = _label(labels, "riot:revision")
    if not url or not revision:
        raise ValueError(f"{version_set}'s release has no manifest URL or revision")
    recipe = _SET_RE.match(_label(labels, "BuildRecipesPackage") or "")
    return Release(
        id=release.get("id") or "",
        version_set=version_set,
        revision=revision,
        manifest_url=url,
        stream=_label(labels, "Stream"),
        artifact_version_id=_label(labels, "riot:artifact_version_id"),
        set_number=int(recipe[1]) if recipe else None,
    )


def latest_release(client, version_set: str, product: str = PRODUCT, sleep=time.sleep) -> Release:
    """The build Patchsieve says is published to a version set, e.g. live-NA1.

    Patchsieve rate-limits bursts, so 429s and 5xx responses are retried.
    """
    url = SIEVE_URL.format(product=product, version_set=version_set)
    for delay in (*RETRY_DELAYS, None):
        response = client.get(url)
        if delay is None or (response.status_code != 429 and response.status_code < 500):
            break
        sleep(delay)
    response.raise_for_status()
    return parse_release(response.json(), version_set)


def default_selections(set_number: int) -> list[Selection]:
    """The plugins the Dec 7 manual extract took, minus audio sample data, plus the en-US string tables."""
    plugins = tuple(f"TFT/Plugins/GameFeatures/{p.format(set=set_number)}/*" for p in PLUGINS)
    return [
        Selection(f"{PAKS}/pakchunk1-WindowsClient.utoc", plugins, EXCLUDE),
        Selection(f"{PAKS}/pakchunk0-WindowsClient.pak", (LOCALE_PATTERN,)),
        Selection(f"{PAKS}/pakchunk1-WindowsClient.pak", (LOCALE_PATTERN,)),
    ]


def extract_release(release: Release, fetcher: BundleFetcher, aes_key: bytes | None, output: str,
                    selections: Iterable[Selection]) -> dict[str, int]:
    """Extract each selection's entries into output; returns the number of files per container."""
    from tft_set_info_tools.unreal import open_container, select_entries
    from tft_set_info_tools.unreal.locres import LocresFile

    response = fetcher.client.get(release.manifest_url)
    response.raise_for_status()
    opener = ManifestOpener(parse_manifest(response.content), fetcher)
    counts = {}
    try:
        for selection in selections:
            container = open_container(selection.container, aes_key=aes_key, opener=opener)
            entries = select_entries(container, selection.include, selection.exclude)
            opener.prefetch(container.read_ranges(entries))
            container.extract(output, entries)
            counts[selection.container] = len(entries)
            logger.info("extracted %d files from %s (%d requests so far)",
                        len(entries), selection.container, fetcher.requests)
    finally:
        opener.close()

    tables = [os.path.join(output, path) for path in STRING_TABLES if os.path.isfile(os.path.join(output, path))]
    if tables:
        strings = LocresFile()
        for path in tables:
            strings.update(LocresFile(path))
        with open(os.path.join(output, STRINGS), "w", encoding="utf-8") as f:
            json.dump(strings.entries, f, ensure_ascii=False, indent=1)
    return counts


def upload_tree(bucket, folder: str, prefix: str, workers: int = 16) -> int:
    paths = [os.path.join(root, name) for root, _, names in os.walk(folder) for name in names]

    def upload(path: str) -> None:
        name = f"{prefix}/{os.path.relpath(path, folder).replace(os.sep, '/')}"
        bucket.blob(name).upload_from_filename(path)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(upload, paths))
    return len(paths)


@dataclass(frozen=True)
class CaptureDestination:
    """Where converted captures go: a snapshot folder the CDragon loader reads.

    Their icons go under `icon_folder`, by channel, or nowhere without one.
    """

    bucket: str
    folder: str
    icon_folder: str | None = None


def upload_capture(release: Release, folder: str, storage_client, destination: CaptureDestination,
                   set_number: int, archive_bucket, version_sets: list[str]
                   ) -> tuple[str, dict, dict | None]:
    """Convert the extract in folder and upload the capture, with its metadata on the object.

    The change record is written to the archive bucket first, so anything
    reacting to the new capture can read it. The icons go up before the
    capture that names them. Returns the capture's name, the change record and
    the icon counts (None without an icon folder).
    """
    import gzip

    from tft_set_info_tools.riotcdn.icons import capture_icons, upload_icons
    from tft_set_info_tools.unreal.assets import ExtractedFiles
    from tft_set_info_tools.unreal.upload import convert

    if not release.stream:
        raise ValueError(f"{release.version_set}'s release has no Stream, so its build can't be named")
    capture_bucket = storage_client.bucket(destination.bucket)
    with tempfile.TemporaryDirectory() as output:
        summary = convert([folder], f"{release.stream}.{release.revision}", output, set_number=set_number,
                          channel=release.channel, source=release.manifest_url)
        path = os.path.join(output, summary["file"])
        with open(path, "rb") as f:
            data = json.loads(gzip.decompress(f.read()))
        record = compare_with_previous(data, set_number, release.channel, release.patch, int(release.revision),
                                       capture_bucket, destination.folder)
        record["version_sets"] = version_sets
        record_name = f"{release.prefix}/{CHANGES}"
        archive_bucket.blob(record_name).upload_from_string(json.dumps(record, indent=1, ensure_ascii=False),
                                                            content_type="application/json")
        icons = None
        if destination.icon_folder:
            icons = asdict(upload_icons(
                ExtractedFiles(folder), capture_icons(data), capture_bucket,
                f"{destination.icon_folder.rstrip('/')}/{release.channel}",
                {"channel": release.channel, "revision": release.revision}))
        name = f"{destination.folder.rstrip('/')}/{summary['file']}"
        metadata = {k: summary[k] for k in ("mirror-target", "source-url", "captured-at", "sha256", "size-bytes",
                                            "channel", "cdragon-version", "cdragon-status")}
        metadata |= change_metadata(record, f"gs://{archive_bucket.name}/{record_name}")
        blob = capture_bucket.blob(name)
        blob.metadata = metadata
        blob.upload_from_filename(path, content_type="application/gzip")
    return name, record, icons


@dataclass
class ArchiveResult:
    archived: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    in_progress: list[str] = field(default_factory=list)
    announced: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class ArchiveError(Exception):
    """Some version sets or builds failed; the rest were archived."""


def _precondition_failed(exc: Exception) -> bool:
    return getattr(exc, "code", None) == 412


def take_lock(bucket, prefix: str, holder: str) -> bool:
    """Create the build's lock object if it doesn't exist; False if another run holds it.

    A lock older than LOCK_TTL is taken over.
    """
    blob = bucket.blob(f"{prefix}/{LOCK}")
    for _ in range(2):
        try:
            blob.upload_from_string(holder, if_generation_match=0)
            return True
        except Exception as exc:
            if not _precondition_failed(exc):
                raise
        held = bucket.get_blob(f"{prefix}/{LOCK}")
        if held is None:
            continue
        if datetime.now(timezone.utc) - held.time_created < LOCK_TTL:
            return False
        logger.warning("taking over %s/%s from a run that didn't finish", prefix, LOCK)
        try:
            held.delete(if_generation_match=held.generation)
        except Exception as exc:
            if not _precondition_failed(exc):
                raise
    return False


def release_lock(bucket, prefix: str) -> None:
    blob = bucket.get_blob(f"{prefix}/{LOCK}")
    if blob is not None:
        blob.delete()


def archive_release(release: Release, version_sets: list[str], bucket, storage_client, aes_key: bytes | None,
                    http_client, set_number: int, work_dir: str | None,
                    capture: CaptureDestination | None) -> dict | None:
    """Archive one build; returns its change record, or None without a capture destination."""
    logger.info("archiving %s (%s, set %d) from %s", release.revision, version_sets[0], set_number, release.id)
    fetcher = BundleFetcher(cdn_from_manifest_url(release.manifest_url), client=http_client)
    with tempfile.TemporaryDirectory(dir=work_dir) as folder:
        counts = extract_release(release, fetcher, aes_key, folder, default_selections(set_number))
        uploaded = upload_tree(bucket, folder, release.prefix)
        capture_name, changes, icons = (upload_capture(release, folder, storage_client, capture, set_number, bucket,
                                                       version_sets) if capture else (None, None, None))
    record = {
        **asdict(release),
        "set_number": set_number,
        "version_sets": version_sets,
        "archived_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": counts,
        "uploaded_files": uploaded,
        "requests": fetcher.requests,
        "capture": f"gs://{capture.bucket}/{capture_name}" if capture else None,
        "changes": {k: changes[k] for k in ("new_patch", "data_changed")} | {"count": len(changes["changes"])}
        if changes else None,
        "icons": icons,
    }
    bucket.blob(f"{release.prefix}/{MARKER}").upload_from_string(json.dumps(record, indent=1),
                                                               content_type="application/json")
    logger.info("archived %d files to gs://%s/%s", uploaded, bucket.name, release.prefix)
    return changes


def is_news(changes: dict | None) -> bool:
    """Whether a build's changes earn a lettered patch: a new patch, or changed game data."""
    return bool(changes) and bool(changes["new_patch"] or changes["data_changed"])


def archive(storage_client, bucket_name: str, version_sets: Iterable[str], aes_key: bytes | None,
            http_client=None, set_number: int | None = None, force: bool = False,
            work_dir: str | None = None, capture: CaptureDestination | None = None,
            announce: Callable[[dict], object] | None = None, sleep=time.sleep) -> ArchiveResult:
    """Archive every build published to any of the version sets, once per revision.

    Each revision is archived from the first version set it's published to.
    With a capture destination, each archived build is also converted and its
    capture uploaded there, before release.json marks the build done. A
    version set or build that fails doesn't stop the others; ArchiveError
    reports them at the end.

    announce is called with the change record of each archived build that
    is news (see is_news), after release.json is written. A failed
    announcement is reported as an error, but the build stays archived.
    """
    if http_client is None:
        import httpx

        http_client = httpx.Client(timeout=120, follow_redirects=True)
    bucket = storage_client.bucket(bucket_name)
    result = ArchiveResult()

    releases: dict[str, tuple[Release, list[str]]] = {}
    for version_set in version_sets:
        try:
            release = latest_release(http_client, version_set, sleep=sleep)
        except Exception as exc:
            logger.error("couldn't read %s from Patchsieve: %s", version_set, exc)
            result.errors.append(f"{version_set}: {exc}")
            continue
        releases.setdefault(release.revision, (release, []))[1].append(version_set)

    holder = f"{os.environ.get('CLOUD_RUN_EXECUTION', 'local')} {datetime.now(timezone.utc).isoformat()}"
    for release, seen_in in releases.values():
        if bucket.blob(f"{release.prefix}/{MARKER}").exists() and not force:
            logger.info("%s (%s) is already archived at %s", release.revision, ", ".join(seen_in), release.prefix)
            result.skipped.append(release.prefix)
            continue
        number = set_number or release.set_number
        if number is None:
            result.errors.append(f"{release.revision}: {seen_in[0]}'s release doesn't name its set; pass --set")
            continue
        if not take_lock(bucket, release.prefix, holder):
            logger.info("another run is archiving %s", release.prefix)
            result.in_progress.append(release.prefix)
            continue
        try:
            changes = archive_release(release, seen_in, bucket, storage_client, aes_key, http_client, number,
                                      work_dir, capture)
            result.archived.append(release.prefix)
        except Exception as exc:
            logger.exception("archiving %s failed", release.prefix)
            result.errors.append(f"{release.revision}: {exc}")
            continue
        finally:
            release_lock(bucket, release.prefix)
        if announce is None or not is_news(changes):
            continue
        try:
            announce(changes)
            result.announced.append(release.prefix)
        except Exception as exc:
            logger.exception("announcing %s failed", release.prefix)
            result.errors.append(f"{release.revision}: archived, but announcing it failed: {exc}")
    if result.errors:
        raise ArchiveError("; ".join(result.errors))
    return result
