"""`riotcdn <command>`: read release manifests from Riot's patch CDN."""

from __future__ import annotations

import argparse
import logging
import os

logger = logging.getLogger(__name__)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="riotcdn_command", required=True)

    list_parser = commands.add_parser("list", help="List a release manifest's files and their sizes.")
    list_parser.add_argument(
        "-p", "--pattern", action="append",
        help="Only files whose path matches this shell-style pattern. Repeatable.",
    )
    list_parser.add_argument("manifest", help="A .manifest file, or its URL.")

    fetch = commands.add_parser("fetch", help="Download a release's files from the CDN's bundles.")
    fetch.add_argument(
        "-p", "--pattern", action="append", required=True,
        help="Download files whose path matches this shell-style pattern. Repeatable.",
    )
    fetch.add_argument("-o", "--output", required=True, help="Directory to download into, keeping the files' paths.")
    fetch.add_argument(
        "--cdn",
        help="Channel URL the bundles are under. Default: taken from the manifest URL, "
             "or the TFT public channel for a manifest file.",
    )
    fetch.add_argument("manifest", help="A .manifest file, or its URL.")


def read_source(source: str) -> bytes:
    if source.startswith(("https://", "http://")):
        import httpx

        response = httpx.get(source, timeout=60, follow_redirects=True)
        response.raise_for_status()
        return response.content
    if not os.path.isfile(source):
        raise FileNotFoundError(f"manifest file not found: {source}")
    with open(source, "rb") as f:
        return f.read()


def list_files(args: argparse.Namespace) -> None:
    from tft_set_info_tools.riotcdn import parse_manifest

    manifest = parse_manifest(read_source(args.manifest))
    files = manifest.find(*args.pattern) if args.pattern else list(manifest.files)
    for f in sorted(files, key=lambda f: f.path):
        print(f"{f.size:>12} {f.path}")


def open_release(source: str, cdn: str | None = None):
    """A release's manifest and a fetcher for its bundles, from a manifest file or URL."""
    from tft_set_info_tools.riotcdn import parse_manifest
    from tft_set_info_tools.riotcdn.remote import DEFAULT_CDN, BundleFetcher, cdn_from_manifest_url

    is_url = source.startswith(("https://", "http://"))
    cdn = cdn or (cdn_from_manifest_url(source) if is_url else DEFAULT_CDN)
    return parse_manifest(read_source(source)), BundleFetcher(cdn)


def fetch_files(args: argparse.Namespace) -> None:
    from tft_set_info_tools.riotcdn.remote import download

    manifest, fetcher = open_release(args.manifest, args.cdn)
    files = manifest.find(*args.pattern)
    if not files:
        raise ValueError(f"no files in the manifest match {', '.join(args.pattern)}")
    for f in files:
        target = os.path.join(args.output, f.path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        logger.info("downloading %s (%d bytes)", f.path, f.size)
        download(f, fetcher, target)
    logger.info("downloaded %d files in %d requests", len(files), fetcher.requests)


def run(args: argparse.Namespace) -> None:
    if args.riotcdn_command == "list":
        list_files(args)
    elif args.riotcdn_command == "fetch":
        fetch_files(args)
