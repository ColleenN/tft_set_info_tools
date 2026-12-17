"""Upload a capture's icons, decoded from the client's textures, as PNGs.

Icons are found by the paths the capture names (``unreal.assets.icon_path``)
and saved gzipped as ``<folder>/<channel>/<icon path>/<timestamp>_<file>.gz``,
the layout mirrored icons have. A new copy is only saved when an icon's
picture has changed, so the last name under an icon's path is its current one.
"""

from __future__ import annotations

import gzip
import hashlib
import logging
import struct
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

from tft_set_info_tools.unreal.assets import ExtractedFiles, icon_path, package_path
from tft_set_info_tools.unreal.textures import decode_texture, to_png

logger = logging.getLogger(__name__)


@dataclass
class IconUpload:
    saved: int = 0
    unchanged: int = 0
    missing: list[str] = field(default_factory=list)
    """Icons the capture names that had no texture, or one that couldn't be decoded."""


def capture_icons(data: dict) -> set[str]:
    """Every icon path a converted capture names."""
    icons = {item.get("icon") for item in data["items"]}
    for set_data in data["setData"]:
        icons.update(trait.get("icon") for trait in set_data["traits"])
        icons.update(charm["icon"] for charm in set_data.get("shopCharms", []))
        for champion in set_data["champions"]:
            icons.update(champion.get(key) for key in ("icon", "squareIcon", "tileIcon"))
            icons.add((champion.get("ability") or {}).get("icon"))
    return {icon for icon in icons if icon}


def texture_files(paths: Iterable[str]) -> dict[str, str]:
    """{icon path: file path} for the packages among the client's file paths."""
    return {icon_path(package_path(path)): path for path in paths if path.endswith(".uasset")}


def _newest_hashes(bucket, folder: str) -> dict[str, str | None]:
    """{icon path: sha256 of its newest copy} for the icons already saved under folder."""
    newest: dict[str, tuple[str, str | None]] = {}
    for blob in bucket.list_blobs(prefix=f"{folder}/"):
        icon, _, copy = blob.name[len(folder) + 1:].rpartition("/")
        if icon not in newest or copy > newest[icon][0]:
            newest[icon] = (copy, (blob.metadata or {}).get("sha256"))
    return {icon: sha256 for icon, (_, sha256) in newest.items()}


def upload_icons(files: ExtractedFiles, icons: Iterable[str], bucket, folder: str, metadata: dict[str, str],
                 workers: int = 16) -> IconUpload:
    """Decode the icons' textures and save those whose PNG differs from its newest copy.

    `folder` is the channel's icon folder; `metadata` goes on each new copy,
    with its sha256. An icon that can't be decoded is logged and reported as
    missing, so one odd texture doesn't hold up a build.
    """
    textures = texture_files(files.files)
    current = _newest_hashes(bucket, folder)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result = IconUpload()
    changed = []
    for icon in sorted(icons):
        path = textures.get(icon)
        if path is None:
            logger.warning("no texture for icon %s", icon)
            result.missing.append(icon)
            continue
        try:
            png = to_png(decode_texture(files.read(path), lambda: files.read(path[:-len("uasset")] + "ubulk")))
        except (struct.error, ValueError, KeyError) as exc:
            logger.warning("couldn't decode icon %s: %s", icon, exc)
            result.missing.append(icon)
            continue
        sha256 = hashlib.sha256(png).hexdigest()
        if current.get(icon) == sha256:
            result.unchanged += 1
        else:
            changed.append((icon, sha256, png))

    def upload(change: tuple[str, str, bytes]) -> None:
        icon, sha256, png = change
        blob = bucket.blob(f"{folder}/{icon}/{stamp}_{icon.rsplit('/', 1)[-1]}.gz")
        blob.metadata = metadata | {"sha256": sha256}
        blob.upload_from_string(gzip.compress(png, mtime=0), content_type="application/gzip")

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(upload, changed))
    result.saved = len(changed)
    logger.info("saved %d icons to gs://%s/%s (%d unchanged, %d missing)",
                result.saved, bucket.name, folder, result.unchanged, len(result.missing))
    return result
