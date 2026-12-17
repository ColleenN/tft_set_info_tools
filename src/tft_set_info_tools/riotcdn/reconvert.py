"""Convert an archived build's extract into a capture again, without downloading the build.

For when the converter or the set data it feeds has changed since the build
was archived. The extract the archive uploaded is read back from the archive
bucket and converted with the current code into a new capture for the CDragon
loader. The new capture carries the build's existing change summary and a
``reconverted`` flag: the build's changes.json and release.json stay as they
are, nothing is announced, and the loader doesn't compare it again (see
loaders/cdragon/changes.py). Later builds are compared with the newest capture
of a revision (see changes.previous_capture), so they're compared with this one.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from tft_set_info_tools.riotcdn.archive import LOCK, MARKER, CaptureDestination, Release, release_lock, take_lock
from tft_set_info_tools.riotcdn.changes import CHANGES, RECONVERTED, change_metadata

logger = logging.getLogger(__name__)

_BOOKKEEPING = (MARKER, CHANGES, LOCK)
_CAPTURE_METADATA = ("mirror-target", "source-url", "captured-at", "sha256", "size-bytes", "channel",
                     "cdragon-version", "cdragon-status")


@dataclass(frozen=True)
class ArchivedBuild:
    release: Release
    set_number: int
    changes: dict | None
    """The build's changes.json, if the archive compared it."""
    capture: str | None = None
    """The gs:// path of the capture the archive made, if it made one."""


class ReconvertError(Exception):
    pass


def find_archived_build(bucket, channel: str, revision: str) -> ArchivedBuild:
    """The archived build of a revision on a channel, from its release.json."""
    markers = [blob for blob in bucket.list_blobs(prefix=f"{channel}/")
               if blob.name.endswith(f"/{revision}/{MARKER}")]
    if not markers:
        raise ReconvertError(f"no archived {channel} build {revision} in gs://{bucket.name}")
    if len(markers) > 1:
        raise ReconvertError(f"{channel} build {revision} is archived more than once: "
                             + ", ".join(blob.name for blob in markers))
    record = json.loads(markers[0].download_as_bytes())
    release = Release(**{key: record.get(key) for key in Release.__dataclass_fields__})
    changes_blob = bucket.get_blob(f"{release.prefix}/{CHANGES}")
    changes = json.loads(changes_blob.download_as_bytes()) if changes_blob is not None else None
    return ArchivedBuild(release, record["set_number"], changes, record.get("capture"))


def _relative(name: str, prefix: str) -> str:
    return name[len(prefix) + 1:]


def download_extract(bucket, prefix: str, folder: str, workers: int = 16) -> int:
    """Download the build's extracted files into folder, leaving out the archive's own records."""
    blobs = [blob for blob in bucket.list_blobs(prefix=f"{prefix}/") if _relative(blob.name, prefix) not in _BOOKKEEPING]
    download_files(blobs, prefix, folder, workers)
    return len(blobs)


def download_files(blobs: list, prefix: str, folder: str, workers: int = 16) -> None:
    """Download an archived build's blobs into folder, at their paths under the build's prefix."""

    def download(blob) -> None:
        path = os.path.join(folder, *_relative(blob.name, prefix).split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(blob.download_as_bytes())

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(download, blobs))


def reconvert(storage_client, bucket_name: str, channel: str, revision: str, capture: CaptureDestination,
              work_dir: str | None = None) -> str:
    """Convert an archived build again and upload the capture; returns the capture's name."""
    from tft_set_info_tools.unreal.upload import convert

    bucket = storage_client.bucket(bucket_name)
    build = find_archived_build(bucket, channel, revision)
    release = build.release
    if not release.stream:
        raise ReconvertError(f"{release.prefix}'s release.json has no stream, so its build can't be named")
    holder = f"{os.environ.get('CLOUD_RUN_EXECUTION', 'local')} reconvert"
    if not take_lock(bucket, release.prefix, holder):
        raise ReconvertError(f"another run is archiving {release.prefix}")
    try:
        with tempfile.TemporaryDirectory(dir=work_dir) as extract, tempfile.TemporaryDirectory(dir=work_dir) as output:
            count = download_extract(bucket, release.prefix, extract)
            logger.info("downloaded %d archived files from gs://%s/%s", count, bucket.name, release.prefix)
            summary = convert([extract], f"{release.stream}.{release.revision}", output,
                              set_number=build.set_number, channel=release.channel, source=release.manifest_url)
            metadata = {key: summary[key] for key in _CAPTURE_METADATA}
            if build.changes is not None:
                metadata |= change_metadata(build.changes, f"gs://{bucket.name}/{release.prefix}/{CHANGES}")
            metadata[RECONVERTED] = "true"
            name = f"{capture.folder.rstrip('/')}/{summary['file']}"
            blob = storage_client.bucket(capture.bucket).blob(name)
            blob.metadata = metadata
            blob.upload_from_filename(os.path.join(output, summary["file"]), content_type="application/gzip")
    finally:
        release_lock(bucket, release.prefix)
    logger.info("reconverted %s into gs://%s/%s", release.prefix, capture.bucket, name)
    return name
