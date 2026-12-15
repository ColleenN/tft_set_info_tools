import gzip
import json

import pytest
import time_machine

from tests.test_riotcdn_archive import (  # noqa: F401  (fixtures)
    CLIENT_CAPTURES, NOW, FakeStorage, _archive_revision, _edit_capture, convertible_http,
)
from tft_set_info_tools.riotcdn.reconvert import ReconvertError, reconvert
from tft_set_info_tools.scripts.cli import main

FIRST = "snapshots/cdragon/client/20261208T070000Z_en_us.json.gz"
AGAIN = "snapshots/cdragon/client/20261210T070000Z_en_us.json.gz"


def _archived(http):
    storage = FakeStorage()
    with time_machine.travel(NOW, tick=False):
        _archive_revision(storage, http, "6086653", "8A6FDD6373DF104C")
    return storage


def _reconvert(storage, revision="6086653"):
    with time_machine.travel("2026-12-10T07:00:00+00:00", tick=False):
        return reconvert(storage, "builds", "live", revision, CLIENT_CAPTURES)


def test_reconvert_makes_a_new_capture_from_the_archived_extract(convertible_http):
    storage = _archived(convertible_http)
    builds = storage.buckets["builds"]
    records = {name: builds.objects[name] for name in ("live/19.1/6086653/release.json",
                                                       "live/19.1/6086653/changes.json")}
    convertible_http.state["payloads"] = {}

    assert _reconvert(storage) == AGAIN

    captures = storage.buckets["metadata"]
    first, again = captures.metadata[FIRST], captures.metadata[AGAIN]
    assert again["reconverted"] == "true"
    assert again["captured-at"] == "2026-12-10T07:00:00Z"
    unchanged = ("source-url", "channel", "cdragon-version", "new-patch", "data-changed", "change-count",
                 "compared-with", "changes")
    assert {k: again[k] for k in unchanged} == {k: first[k] for k in unchanged}
    assert json.loads(gzip.decompress(captures.objects[AGAIN])) == json.loads(gzip.decompress(captures.objects[FIRST]))
    assert {name: builds.objects[name] for name in records} == records
    assert not any(name.endswith("archive.lock") for name in builds.objects)


def test_reconverting_a_build_that_isnt_archived_fails(convertible_http):
    storage = _archived(convertible_http)
    with pytest.raises(ReconvertError, match="6110175"):
        _reconvert(storage, "6110175")
    assert list(storage.buckets["metadata"].objects) == [FIRST]


def test_a_build_locked_by_another_run_isnt_reconverted(convertible_http):
    storage = _archived(convertible_http)
    storage.buckets["builds"].store("live/19.1/6086653/archive.lock", b"other run")
    with pytest.raises(ReconvertError, match="another run"):
        _reconvert(storage)
    assert list(storage.buckets["metadata"].objects) == [FIRST]


def test_the_next_build_is_compared_with_the_reconverted_capture(convertible_http):
    storage = _archived(convertible_http)

    def nerf(data):
        champion = data["setData"][0]["champions"][0]
        champion["cost"] = (champion["cost"] or 0) + 1

    _edit_capture(storage, FIRST, nerf)
    _reconvert(storage)
    with time_machine.travel("2026-12-11T07:00:00+00:00", tick=False):
        record = _archive_revision(storage, convertible_http, "6090000", "9999999999999999")
    assert record["compared_with"]["capture"] == AGAIN
    assert record["data_changed"] is False


def test_cli_reconvert_needs_both_buckets(monkeypatch, capsys):
    for var in ("TFT_ARCHIVE_BUCKET", "TFT_ARCHIVE_CAPTURE_BUCKET"):
        monkeypatch.delenv(var, raising=False)
    assert main(["riotcdn", "reconvert", "--revision", "6110175"]) != 0
    error = capsys.readouterr().err
    assert "--bucket or $TFT_ARCHIVE_BUCKET" in error
    assert "--capture-bucket or $TFT_ARCHIVE_CAPTURE_BUCKET" in error
