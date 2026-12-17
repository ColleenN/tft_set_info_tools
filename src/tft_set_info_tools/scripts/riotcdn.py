"""`riotcdn <command>`: read release manifests from Riot's patch CDN."""

from __future__ import annotations

import argparse
import json
import logging
import os

logger = logging.getLogger(__name__)

BUCKET_ENV_VAR = "TFT_ARCHIVE_BUCKET"
VERSION_SETS_ENV_VAR = "TFT_ARCHIVE_VERSION_SETS"
WORK_DIR_ENV_VAR = "TFT_ARCHIVE_WORK_DIR"
CAPTURE_BUCKET_ENV_VAR = "TFT_ARCHIVE_CAPTURE_BUCKET"
CAPTURE_FOLDER_ENV_VAR = "TFT_ARCHIVE_CAPTURE_FOLDER"
ICON_FOLDER_ENV_VAR = "TFT_ARCHIVE_ICON_FOLDER"
ANNOUNCE_TOPIC_ENV_VAR = "TFT_ARCHIVE_ANNOUNCE_TOPIC"
DEFAULT_CAPTURE_FOLDER = "snapshots/cdragon/client"
DEFAULT_VERSION_SETS = ["live-NA1"]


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

    archive = commands.add_parser(
        "archive",
        help="Extract the build Patchsieve says is published and upload it to a bucket, unless already archived.",
    )
    archive.add_argument("--bucket", help=f"Bucket to archive into. Default: ${BUCKET_ENV_VAR}.")
    archive.add_argument(
        "--version-set", action="append", dest="version_sets",
        help=f"Patchsieve version set to follow, e.g. live-NA1. Repeatable; a revision is archived once. "
             f"Default: ${VERSION_SETS_ENV_VAR} (comma-separated), else {DEFAULT_VERSION_SETS[0]}.",
    )
    archive.add_argument("--set", type=int, dest="set_number",
                         help="Set number for the plugin names. Default: from the release's build recipe.")
    archive.add_argument("--force", action="store_true", help="Archive again even if the build is already archived.")
    archive.add_argument("--work-dir", help=f"Where to extract before uploading. Default: ${WORK_DIR_ENV_VAR}, else /tmp.")
    archive.add_argument(
        "--capture-bucket",
        help=f"Also convert each build and upload its capture to this bucket, for the reference table loader. "
             f"Default: ${CAPTURE_BUCKET_ENV_VAR}; unset means no capture.",
    )
    archive.add_argument(
        "--capture-folder",
        help=f"Folder in the capture bucket. Default: ${CAPTURE_FOLDER_ENV_VAR}, else {DEFAULT_CAPTURE_FOLDER}.",
    )
    archive.add_argument(
        "--icon-folder",
        help=f"Folder in the capture bucket for the captures' icons, saved under <channel>/. "
             f"Default: ${ICON_FOLDER_ENV_VAR}; unset saves no icons.",
    )
    archive.add_argument(
        "--announce-topic",
        help=f"Pub/Sub topic (projects/<project>/topics/<name>) that gets the change record of each build that "
             f"starts a patch or changes the game data. Needs a capture bucket. "
             f"Default: ${ANNOUNCE_TOPIC_ENV_VAR}; unset announces nothing.",
    )

    reconvert = commands.add_parser(
        "reconvert",
        help="Convert an archived build's extract into a new capture with the current code, without downloading "
             "the build again. Its change record stays as it was and nothing is announced.",
    )
    reconvert.add_argument("--revision", required=True, help="The build's revision, e.g. 6110175.")
    reconvert.add_argument("--channel", default="live", help="The channel it was archived under. Default: live.")
    reconvert.add_argument("--bucket", help=f"Bucket the build is archived in. Default: ${BUCKET_ENV_VAR}.")
    reconvert.add_argument("--work-dir", help=f"Where to convert. Default: ${WORK_DIR_ENV_VAR}, else /tmp.")
    reconvert.add_argument("--capture-bucket", help=f"Bucket for the capture. Default: ${CAPTURE_BUCKET_ENV_VAR}.")
    reconvert.add_argument(
        "--capture-folder",
        help=f"Folder in the capture bucket. Default: ${CAPTURE_FOLDER_ENV_VAR}, else {DEFAULT_CAPTURE_FOLDER}.",
    )

    icons = commands.add_parser(
        "icons",
        help="Save the icons of a build that's already archived, without downloading it again. They become the "
             "channel's current icons, so use its newest build.",
    )
    icons.add_argument("--revision", required=True, help="The build's revision, e.g. 6161465.")
    icons.add_argument("--channel", default="live", help="The channel it was archived under. Default: live.")
    icons.add_argument("--bucket", help=f"Bucket the build is archived in. Default: ${BUCKET_ENV_VAR}.")
    icons.add_argument("--icon-folder", help=f"Folder in the capture's bucket. Default: ${ICON_FOLDER_ENV_VAR}.")
    icons.add_argument("--work-dir", help=f"Where to put the textures. Default: ${WORK_DIR_ENV_VAR}, else /tmp.")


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


def archive_build(args: argparse.Namespace) -> None:
    from tft_set_info_tools.riotcdn.archive import CaptureDestination, archive
    from tft_set_info_tools.scripts.unreal import AES_KEY_ENV_VAR
    from tft_set_info_tools.unreal.codecs import parse_aes_key

    bucket = args.bucket or os.environ.get(BUCKET_ENV_VAR)
    if not bucket:
        raise ValueError(f"missing --bucket or ${BUCKET_ENV_VAR}")
    version_sets = args.version_sets or [
        v.strip() for v in os.environ.get(VERSION_SETS_ENV_VAR, "").split(",") if v.strip()
    ] or DEFAULT_VERSION_SETS
    key = os.environ.get(AES_KEY_ENV_VAR)
    if not key:
        raise ValueError(f"missing ${AES_KEY_ENV_VAR}: the client's containers are encrypted")

    capture_bucket = args.capture_bucket or os.environ.get(CAPTURE_BUCKET_ENV_VAR)
    capture = CaptureDestination(
        capture_bucket,
        args.capture_folder or os.environ.get(CAPTURE_FOLDER_ENV_VAR) or DEFAULT_CAPTURE_FOLDER,
        args.icon_folder or os.environ.get(ICON_FOLDER_ENV_VAR),
    ) if capture_bucket else None
    topic = args.announce_topic or os.environ.get(ANNOUNCE_TOPIC_ENV_VAR)
    if topic and capture is None:
        raise ValueError("announcing builds needs a capture bucket: the changes come from comparing captures")
    announce = None
    if topic:
        from tft_set_info_tools.riotcdn.announce import PubSubAnnouncer

        announce = PubSubAnnouncer(topic)

    from google.cloud import storage

    with storage.Client() as client:
        result = archive(client, bucket, version_sets, parse_aes_key(key), set_number=args.set_number,
                         force=args.force, work_dir=args.work_dir or os.environ.get(WORK_DIR_ENV_VAR),
                         capture=capture, announce=announce)
    print(json.dumps({"archived": result.archived, "skipped": result.skipped, "in_progress": result.in_progress,
                      "announced": result.announced}))


def reconvert_build(args: argparse.Namespace) -> None:
    from tft_set_info_tools.riotcdn.archive import CaptureDestination
    from tft_set_info_tools.riotcdn.reconvert import reconvert

    bucket = args.bucket or os.environ.get(BUCKET_ENV_VAR)
    capture_bucket = args.capture_bucket or os.environ.get(CAPTURE_BUCKET_ENV_VAR)
    missing = [f"--{name} or ${env}" for name, value, env in
               [("bucket", bucket, BUCKET_ENV_VAR), ("capture-bucket", capture_bucket, CAPTURE_BUCKET_ENV_VAR)]
               if not value]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    capture = CaptureDestination(
        capture_bucket, args.capture_folder or os.environ.get(CAPTURE_FOLDER_ENV_VAR) or DEFAULT_CAPTURE_FOLDER)

    from google.cloud import storage

    with storage.Client() as client:
        name = reconvert(client, bucket, args.channel, args.revision, capture,
                         work_dir=args.work_dir or os.environ.get(WORK_DIR_ENV_VAR))
    print(json.dumps({"capture": f"gs://{capture.bucket}/{name}"}))


def save_icons(args: argparse.Namespace) -> None:
    from dataclasses import asdict

    from tft_set_info_tools.riotcdn.archived_icons import save_archived_icons

    bucket = args.bucket or os.environ.get(BUCKET_ENV_VAR)
    icon_folder = args.icon_folder or os.environ.get(ICON_FOLDER_ENV_VAR)
    missing = [f"--{name} or ${env}" for name, value, env in
               [("bucket", bucket, BUCKET_ENV_VAR), ("icon-folder", icon_folder, ICON_FOLDER_ENV_VAR)] if not value]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")

    from google.cloud import storage

    with storage.Client() as client:
        result = save_archived_icons(client, bucket, args.channel, args.revision, icon_folder,
                                     work_dir=args.work_dir or os.environ.get(WORK_DIR_ENV_VAR))
    print(json.dumps(asdict(result)))


def run(args: argparse.Namespace) -> None:
    if args.riotcdn_command == "list":
        list_files(args)
    elif args.riotcdn_command == "fetch":
        fetch_files(args)
    elif args.riotcdn_command == "archive":
        archive_build(args)
    elif args.riotcdn_command == "reconvert":
        reconvert_build(args)
    elif args.riotcdn_command == "icons":
        save_icons(args)
