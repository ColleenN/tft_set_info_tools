"""`unreal <command>`: list and extract files from the standalone TFT client's Unreal containers,
and convert extracted files into a set data capture."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

AES_KEY_ENV_VAR = "TFT_UE_AES_KEY"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="unreal_command", required=True)

    container_args = argparse.ArgumentParser(add_help=False)
    container_args.add_argument(
        "-k", "--aes-key",
        help=f"AES-256 key in hex, for encrypted containers. Default: ${AES_KEY_ENV_VAR}.",
    )
    container_args.add_argument(
        "-p", "--pattern", action="append",
        help="Only files whose path matches this shell-style pattern. Repeatable.",
    )
    container_args.add_argument(
        "-x", "--exclude", action="append",
        help="Leave out files whose path matches this shell-style pattern. Repeatable.",
    )
    container_args.add_argument(
        "-m", "--manifest",
        help="Read the container from this release manifest (a file or URL) on Riot's CDN instead of disk. "
             "CONTAINER is then its path in the manifest, e.g. TFT/Content/Paks/pakchunk1-WindowsClient.utoc.",
    )
    container_args.add_argument(
        "--cdn", help="With --manifest: the channel URL its bundles are under. Default: from the manifest URL.",
    )
    container_args.add_argument("container", help=".pak file, or the .utoc or .ucas file of an IoStore container.")

    commands.add_parser("list", parents=[container_args], help="List a container's files and their sizes.")

    extract = commands.add_parser("extract", parents=[container_args], help="Extract a container's files.")
    extract.add_argument("-o", "--output", help="Directory to extract into. Default: the container's path without its extension.")
    extract.add_argument("--lazy", action="store_true", help="Skip files that already exist.")

    locres = commands.add_parser("locres-dump", help="Merge .locres string tables and write them as JSON.")
    locres.add_argument("-o", "--output", help="JSON file to write. Default: stdout.")
    locres.add_argument("locres", nargs="+", help=".locres files, merged in order; later files win.")

    convert = commands.add_parser(
        "convert", help="Convert extracted client files into a gzipped en_us.json capture and its metadata.")
    convert.add_argument("-b", "--build", required=True, help="The client build, e.g. rls-19.1.0.6018196.")
    convert.add_argument("-o", "--output", required=True, help="Directory to write the capture and its metadata into.")
    convert.add_argument("-s", "--set", type=int, dest="set_number",
                         help="Set number. Default: the highest set with champions.")
    convert.add_argument("--locale", default="en-US", help="Locale of the strings to use. Default: en-US.")
    convert.add_argument("--channel", default="live", help="Channel the files were extracted from, for the metadata. Default: live.")
    convert.add_argument("--source", help="Where the files came from, e.g. the release manifest URL, for the metadata.")
    convert.add_argument("--raw", help="Also write the export before the loader-facing fixes, to compare against.")
    convert.add_argument("extracted", nargs="+", help="Folders of files extracted with `unreal extract`.")


def open_from_args(args: argparse.Namespace):
    """The container, and the opener reading it from a release manifest when --manifest is given."""
    from tft_set_info_tools.unreal import open_container
    from tft_set_info_tools.unreal.codecs import parse_aes_key

    key = args.aes_key or os.environ.get(AES_KEY_ENV_VAR)
    aes_key = parse_aes_key(key) if key else None
    if args.manifest:
        from tft_set_info_tools.riotcdn.remote import ManifestOpener
        from tft_set_info_tools.scripts.riotcdn import open_release

        opener = ManifestOpener(*open_release(args.manifest, args.cdn))
        return open_container(args.container, aes_key=aes_key, opener=opener), opener
    if not os.path.isfile(args.container):
        raise FileNotFoundError(f"container file not found: {args.container}")
    return open_container(args.container, aes_key=aes_key), None


def select_from_args(container, args: argparse.Namespace) -> list:
    from tft_set_info_tools.unreal import select_entries

    return select_entries(container, args.pattern, args.exclude)


def list_files(args: argparse.Namespace) -> None:
    container, _ = open_from_args(args)
    for entry in sorted(select_from_args(container, args), key=lambda e: e.path):
        print(f"{entry.length:>10} {entry.path}")


def extract_files(args: argparse.Namespace) -> None:
    container, opener = open_from_args(args)
    default = os.path.basename(args.container) if opener else args.container
    output = Path(args.output or os.path.splitext(default)[0])
    if output.exists() and not output.is_dir():
        raise NotADirectoryError(f"output is not a directory: {output}")
    entries = select_from_args(container, args)
    if opener is not None:
        needed = [e for e in entries if not (args.lazy and (output / e.path).exists())]
        opener.prefetch(container.read_ranges(needed))
        print(f"fetched {len(needed)} files' data in {opener.fetcher.requests} requests", file=sys.stderr)
    container.extract(output, entries, overwrite=not args.lazy)


def dump_locres(args: argparse.Namespace) -> None:
    from tft_set_info_tools.unreal.locres import LocresFile

    table = LocresFile()
    for path in args.locres:
        if not os.path.isfile(path):
            raise FileNotFoundError(f"locres file not found: {path}")
        table.update(LocresFile(path))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(table.entries, f, ensure_ascii=False, indent=1)
    else:
        json.dump(table.entries, sys.stdout, ensure_ascii=False, indent=1)
        print()


def convert_files(args: argparse.Namespace) -> None:
    from tft_set_info_tools.unreal.upload import convert

    summary = convert(args.extracted, args.build, args.output, set_number=args.set_number, locale=args.locale,
                      channel=args.channel, source=args.source, raw_output=args.raw)
    print(json.dumps(summary, indent=1))


def run(args: argparse.Namespace) -> None:
    if args.unreal_command == "list":
        list_files(args)
    elif args.unreal_command == "extract":
        extract_files(args)
    elif args.unreal_command == "locres-dump":
        dump_locres(args)
    elif args.unreal_command == "convert":
        convert_files(args)
