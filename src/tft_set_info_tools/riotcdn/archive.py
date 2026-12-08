"""Archive a published client build: find it in Patchsieve, extract chosen files from the CDN, upload them.

A build is archived under ``<channel>/<patch>/<revision>/`` with a
``release.json`` written last, so a build whose release.json exists is
complete and gets skipped. Given a capture destination, the extract is also
converted to a CDragon-shaped capture there, for the reference table loader.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from tft_set_info_tools.riotcdn.manifest import parse_manifest
from tft_set_info_tools.riotcdn.remote import BundleFetcher, ManifestOpener, cdn_from_manifest_url

logger = logging.getLogger(__name__)

SIEVE_URL = ("https://sieve.services.riotcdn.net/api/v1/products/{product}/version-sets/{version_set}"
             "?q[artifact_type_id]=client&q[platform]=windows&q[published]=true")
PRODUCT = "teamfighttactics"
MARKER = "release.json"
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


def latest_release(client, version_set: str, product: str = PRODUCT) -> Release:
    """The build Patchsieve says is published to a version set, e.g. live-NA1."""
    response = client.get(SIEVE_URL.format(product=product, version_set=version_set))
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
    """Where converted captures go: a snapshot folder the CDragon loader reads."""

    bucket: str
    folder: str


def upload_capture(release: Release, folder: str, storage_client, destination: CaptureDestination,
                   set_number: int) -> str:
    """Convert the extract in folder and upload the capture, with its metadata on the object; returns its name."""
    from tft_set_info_tools.unreal.upload import convert

    if not release.stream:
        raise ValueError(f"{release.version_set}'s release has no Stream, so its build can't be named")
    with tempfile.TemporaryDirectory() as output:
        summary = convert([folder], f"{release.stream}.{release.revision}", output, set_number=set_number,
                          channel=release.channel, source=release.manifest_url)
        name = f"{destination.folder.rstrip('/')}/{summary['file']}"
        metadata = {k: summary[k] for k in ("mirror-target", "source-url", "captured-at", "sha256", "size-bytes",
                                            "channel", "cdragon-version", "cdragon-status")}
        blob = storage_client.bucket(destination.bucket).blob(name)
        blob.metadata = metadata
        blob.upload_from_filename(os.path.join(output, summary["file"]), content_type="application/gzip")
    return name


@dataclass
class ArchiveResult:
    archived: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def archive(storage_client, bucket_name: str, version_sets: Iterable[str], aes_key: bytes | None,
            http_client=None, set_number: int | None = None, force: bool = False,
            work_dir: str | None = None, capture: CaptureDestination | None = None) -> ArchiveResult:
    """Archive the build published to each version set, once per revision.

    With a capture destination, each archived build is also converted and its
    capture uploaded there, before release.json marks the build done.
    """
    if http_client is None:
        import httpx

        http_client = httpx.Client(timeout=120, follow_redirects=True)
    bucket = storage_client.bucket(bucket_name)
    result = ArchiveResult()
    seen = set()
    for version_set in version_sets:
        release = latest_release(http_client, version_set)
        if release.revision in seen:
            continue
        seen.add(release.revision)
        marker = bucket.blob(f"{release.prefix}/{MARKER}")
        if marker.exists() and not force:
            logger.info("%s (%s) is already archived at %s", release.revision, version_set, release.prefix)
            result.skipped.append(release.prefix)
            continue
        number = set_number or release.set_number
        if number is None:
            raise ValueError(f"{version_set}'s release doesn't name its set; pass --set")
        logger.info("archiving %s (%s, set %d) from %s", release.revision, version_set, number, release.id)
        fetcher = BundleFetcher(cdn_from_manifest_url(release.manifest_url), client=http_client)
        with tempfile.TemporaryDirectory(dir=work_dir) as folder:
            counts = extract_release(release, fetcher, aes_key, folder, default_selections(number))
            uploaded = upload_tree(bucket, folder, release.prefix)
            capture_name = upload_capture(release, folder, storage_client, capture, number) if capture else None
        record = {
            **asdict(release),
            "set_number": number,
            "archived_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "files": counts,
            "uploaded_files": uploaded,
            "requests": fetcher.requests,
            "capture": f"gs://{capture.bucket}/{capture_name}" if capture else None,
        }
        marker.upload_from_string(json.dumps(record, indent=1), content_type="application/json")
        logger.info("archived %d files to gs://%s/%s", uploaded, bucket_name, release.prefix)
        result.archived.append(release.prefix)
    return result
