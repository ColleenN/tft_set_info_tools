"""`riotcdn <command>`: read release manifests from Riot's patch CDN."""

from __future__ import annotations

import argparse
import os


def add_arguments(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="riotcdn_command", required=True)

    list_parser = commands.add_parser("list", help="List a release manifest's files and their sizes.")
    list_parser.add_argument(
        "-p", "--pattern", action="append",
        help="Only files whose path matches this shell-style pattern. Repeatable.",
    )
    list_parser.add_argument("manifest", help="A .manifest file, or its URL.")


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


def run(args: argparse.Namespace) -> None:
    if args.riotcdn_command == "list":
        list_files(args)
