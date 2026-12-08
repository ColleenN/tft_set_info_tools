"""Read builds published on Riot's patch CDN, starting from their release manifests."""

from __future__ import annotations

from tft_set_info_tools.riotcdn.manifest import Chunk, Manifest, ManifestFile, parse_manifest

__all__ = ["Chunk", "Manifest", "ManifestFile", "parse_manifest"]
