"""Save the icons of a build that's already archived, without downloading the build.

For builds archived before the archive saved icons. Only the textures the
build's newest capture names are read back from the archive bucket, so a build
whose icon paths were wrong can be reconverted and then have its icons saved.
"""

from __future__ import annotations

import gzip
import json
import logging
import tempfile

from tft_set_info_tools.riotcdn.changes import parse_cdragon_version
from tft_set_info_tools.riotcdn.icons import IconUpload, capture_icons, texture_files, upload_icons
from tft_set_info_tools.riotcdn.reconvert import download_files, find_archived_build
from tft_set_info_tools.unreal.assets import ExtractedFiles

logger = logging.getLogger(__name__)


def newest_capture(bucket, folder: str, channel: str, revision: str) -> str | None:
    """The newest capture of a build in folder, counting ones made by reconverting it."""
    names = []
    for blob in bucket.list_blobs(prefix=f"{folder}/"):
        metadata = blob.metadata or {}
        version = parse_cdragon_version(metadata.get("cdragon-version"))
        if metadata.get("channel") == channel and version and version[1] == int(revision):
            names.append(blob.name)
    return max(names, default=None)


def save_archived_icons(storage_client, bucket_name: str, channel: str, revision: str, icon_folder: str,
                        work_dir: str | None = None) -> IconUpload:
    """Save an archived build's icons under `<icon_folder>/<channel>` in its capture's bucket.

    The icons saved become the channel's current ones, so this should only be
    run for its newest build.
    """
    bucket = storage_client.bucket(bucket_name)
    build = find_archived_build(bucket, channel, revision)
    if not build.capture:
        raise ValueError(f"{build.release.prefix} was archived without a capture, which names the icons to save")
    capture_bucket_name, _, capture_name = build.capture.removeprefix("gs://").partition("/")
    capture_bucket = storage_client.bucket(capture_bucket_name)
    capture_name = newest_capture(capture_bucket, capture_name.rpartition("/")[0], channel, revision) or capture_name
    icons = capture_icons(json.loads(gzip.decompress(capture_bucket.blob(capture_name).download_as_bytes())))

    prefix = f"{build.release.prefix}/"
    names = {blob.name.removeprefix(prefix): blob for blob in bucket.list_blobs(prefix=prefix)}
    wanted = []
    for icon, path in texture_files(names).items():
        if icon in icons:
            wanted += [names[p] for p in (path, path[:-len("uasset")] + "ubulk") if p in names]
    with tempfile.TemporaryDirectory(dir=work_dir) as folder:
        download_files(wanted, build.release.prefix, folder)
        logger.info("downloaded %d texture files from gs://%s/%s", len(wanted), bucket.name, build.release.prefix)
        return upload_icons(ExtractedFiles(folder), icons, capture_bucket, f"{icon_folder.rstrip('/')}/{channel}",
                            {"channel": channel, "revision": revision})
