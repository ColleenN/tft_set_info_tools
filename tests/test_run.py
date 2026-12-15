import copy
import gzip
import json

import pytest

pytest.importorskip("google.cloud.bigquery")

from tft_set_info_tools.loaders.cdragon.run import load_snapshots  # noqa: E402
from tests.test_bigquery import FakeClient as FakeBigQuery  # noqa: E402


def set_entry(number, mutator):
    return {
        "number": number,
        "mutator": mutator,
        "name": f"Set{number}",
        "items": ["TFT_Item_RecurveBow"],
        "augments": [],
        "champions": [
            {
                "name": "Zilean",
                "apiName": f"TFT{number}_Zilean",
                "cost": 2,
                "role": "support",
                "traits": ["Chrono"],
                "stats": {"hp": 550.0},
            }
        ],
        "traits": [
            {
                "name": "Chrono",
                "apiName": f"TFT{number}_Chrono",
                "desc": "Chrono desc",
                "effects": [{"minUnits": 2, "maxUnits": 4, "style": 3}],
            }
        ],
    }


PAYLOAD = {
    "items": [
        {
            "apiName": "TFT_Item_RecurveBow",
            "name": "Recurve Bow",
            "tags": ["component"],
            "effects": {},
            "incompatibleTraits": [],
            "unique": False,
            "composition": [],
        }
    ],
    "setData": [
        set_entry(15, "TFTSet15"),
        set_entry(16, "TFTSet16"),
        set_entry(16, "TFTSet16_PAIRS"),
    ],
}
VERSION = "16.21.8298620+branch.releases-16-21.content.release"


class FakeBlob:
    def __init__(self, name, payload, metadata):
        self.name = name
        self._content = gzip.compress(json.dumps(payload).encode())
        self.metadata = metadata

    def download_as_bytes(self):
        return self._content


class FakeStorage:
    def __init__(self, blobs):
        self.blobs = {blob.name: blob for blob in blobs}

    def list_blobs(self, bucket, prefix):
        return [blob for name, blob in self.blobs.items() if name.startswith(prefix)]

    def bucket(self, bucket_name):
        blobs = self.blobs

        class FakeBucket:
            def get_blob(self, name):
                return blobs.get(name)

            def blob(self, name):
                return blobs[name]

            def list_blobs(self, prefix=""):
                return [blob for name, blob in blobs.items() if name.startswith(prefix)]

        return FakeBucket()


def data_blob(stamp, channel="pbe", payload=PAYLOAD, **metadata):
    return FakeBlob(
        f"snapshots/cdragon/{channel}/{stamp}_en_us.json.gz",
        payload,
        {"channel": channel, "cdragon-version": VERSION, **{k.replace("_", "-"): v for k, v in metadata.items()}},
    )


def run(storage, bigquery=None, min_set=16, channels=("pbe",)):
    bigquery = bigquery or FakeBigQuery()
    return load_snapshots(storage, bigquery, "bucket", "ref", min_set, channels), bigquery


def loads_by_table(bigquery):
    tables = {}
    for destination, rows, _ in bigquery.loads:
        tables.setdefault(destination.rsplit(".", 1)[-1], []).extend(rows)
    return tables


def test_loads_a_capture_with_version_columns():
    storage = FakeStorage([data_blob("20261116T000000Z", cdragon_status="2026-11-16T00:00:00Z done")])

    result, bigquery = run(storage)

    assert result.loaded == ["snapshots/cdragon/pbe/20261116T000000Z_en_us.json.gz"]
    tables = loads_by_table(bigquery)
    [unit] = tables["units"]
    assert unit["set_number"] == 16
    assert unit["mutator"] == "TFTSet16"
    assert unit["build"] == "16.21.829.8620"
    assert unit["channel"] == "pbe"
    assert unit["cdragon_status"] == "2026-11-16T00:00:00Z done"
    assert unit["captured_at"] == "2026-11-16T00:00:00+00:00"
    assert unit["stats"] == {"hp": 550.0}
    [record] = tables["loaded_captures"]
    assert record["outcome"] == "loaded"
    assert record["detail"] == "sets: 16"


def test_loaded_captures_row_is_written_last():
    _, bigquery = run(FakeStorage([data_blob("20261116T000000Z")]))
    assert bigquery.loads[-1][0].endswith(".loaded_captures")


def test_capture_without_a_status_is_loaded():
    result, bigquery = run(FakeStorage([data_blob("20261116T000000Z")]))
    assert len(result.loaded) == 1
    assert loads_by_table(bigquery)["units"][0]["cdragon_status"] is None


def test_capture_cdragon_had_not_finished_is_skipped():
    storage = FakeStorage([data_blob("20261116T000000Z", cdragon_status="2026-11-16T00:00:00Z running")])

    result, bigquery = run(storage)

    assert len(result.skipped) == 1
    tables = loads_by_table(bigquery)
    assert set(tables) == {"loaded_captures"}
    assert tables["loaded_captures"][0]["outcome"] == "skipped"


def recorded(*captures):
    return FakeBigQuery(
        {
            "SELECT DISTINCT source_object, channel FROM `proj.ref.loaded_captures`": [
                {"source_object": name, "channel": channel} for name, channel in captures
            ]
        }
    )


def test_already_recorded_captures_are_not_reloaded():
    blob = data_blob("20261116T000000Z")

    result, bigquery = run(FakeStorage([blob]), recorded((blob.name, "pbe")))

    assert result.loaded == []
    assert bigquery.loads == []


def test_a_capture_recorded_on_another_channel_still_loads():
    blob = data_blob("20261116T000000Z")

    result, _ = run(FakeStorage([blob]), recorded((blob.name, "live")))

    assert result.loaded == [blob.name]


def test_a_failing_capture_is_left_unrecorded_and_the_rest_still_load():
    broken = data_blob("20261115T000000Z", payload={"not": "cdragon"})
    good = data_blob("20261116T000000Z")

    result, bigquery = run(FakeStorage([broken, good]))

    assert result.failed == [broken.name]
    assert result.loaded == [good.name]
    recorded = [row["source_object"] for row in loads_by_table(bigquery)["loaded_captures"]]
    assert recorded == [good.name]


def test_pairs_with_the_team_planner_capture():
    team_planner = FakeBlob(
        "snapshots/cdragon-teamplanner/pbe/20261115T000000Z_tftchampions-teamplanner.json.gz",
        {"TFTSet16": []},
        {"channel": "pbe"},
    )
    _, bigquery = run(FakeStorage([data_blob("20261116T000000Z"), team_planner]))
    assert loads_by_table(bigquery)["loaded_captures"][0]["team_planner_object"] == team_planner.name


def test_a_folder_loads_again_under_an_overriding_channel():
    blob = data_blob("20261116T000000Z", channel="pbe-manual")
    blob.metadata["channel"] = "pbe"

    result, bigquery = run(
        FakeStorage([blob]), recorded((blob.name, "pbe")), channels=("pbe-manual", "pbe-manual:live")
    )

    assert result.loaded == [blob.name]
    assert {row["channel"] for row in loads_by_table(bigquery)["units"]} == {"live"}
    assert [row["channel"] for row in loads_by_table(bigquery)["loaded_captures"]] == ["live"]


def client_version(revision, patch="16.1"):
    return f"{patch}.{revision}+rls-{patch}.0.{revision}"


def client_blob(stamp, revision, payload=PAYLOAD, **metadata):
    return FakeBlob(
        f"snapshots/cdragon/client/{stamp}_en_us.json.gz",
        payload,
        {"channel": "live", "cdragon-version": client_version(revision),
         **{k.replace("_", "-"): v for k, v in metadata.items()}},
    )


def with_zilean_cost(cost):
    payload = copy.deepcopy(PAYLOAD)
    for entry in payload["setData"]:
        entry["champions"][0]["cost"] = cost
    return payload


def change_rows(bigquery):
    return {row["source_object"]: row for row in loads_by_table(bigquery).get("capture_changes", [])}


def test_metadata_that_disagrees_with_the_comparison_is_logged(caplog):
    first = client_blob("20261208T104030Z", 6086653)
    second = client_blob("20261209T020336Z", 6110175, new_patch="false", data_changed="true")

    _, bigquery = run(FakeStorage([first, second]), channels=("client",))

    assert change_rows(bigquery)[second.name]["data_changed"] is False
    assert "metadata says data-changed=true" in caplog.text


def test_each_change_gets_a_details_row_before_its_summary():
    first = client_blob("20261208T104030Z", 6086653)
    changed = client_blob("20261209T020336Z", 6110175, payload=with_zilean_cost(3))

    _, bigquery = run(FakeStorage([first, changed]), channels=("client",))

    [detail] = loads_by_table(bigquery)["capture_change_details"]
    assert detail["source_object"] == changed.name
    assert (detail["kind"], detail["api_name"], detail["field"]) == ("unit", "TFT16_Zilean", "cost")
    assert (json.loads(detail["old_value"]), json.loads(detail["new_value"])) == (2, 3)
    assert detail["compared_with"] == client_version(6086653)
    assert detail["summary"] == "Zilean (unit) cost: 2 → 3"
    tables = [destination.rsplit(".", 1)[-1] for destination, _, _ in bigquery.loads]
    assert tables.index("capture_change_details") < len(tables) - 1 - tables[::-1].index("capture_changes")


def test_a_client_capture_without_flags_is_compared_with_the_build_before_it():
    first = client_blob("20261208T104030Z", 6086653)
    same = client_blob("20261208T174324Z", 6090000)
    changed = client_blob("20261209T020336Z", 6110175, payload=with_zilean_cost(3))

    _, bigquery = run(FakeStorage([first, same, changed]), channels=("client",))

    rows = change_rows(bigquery)
    assert (rows[first.name]["new_patch"], rows[first.name]["compared_with"]) == (True, None)
    assert (rows[same.name]["new_patch"], rows[same.name]["data_changed"]) == (False, False)
    assert rows[changed.name]["data_changed"] is True
    assert rows[changed.name]["change_count"] == 1
    assert rows[changed.name]["compared_with"] == client_version(6090000)
    assert {row["origin"] for row in rows.values()} == {"computed"}


def test_a_reconverted_capture_is_loaded_but_not_compared_again():
    first = client_blob("20261208T104030Z", 6086653)
    archived = client_blob("20261209T020336Z", 6110175, payload=with_zilean_cost(3))
    again = client_blob("20261214T120000Z", 6110175, payload=with_zilean_cost(3), reconverted="true")

    result, bigquery = run(FakeStorage([first, archived, again]), channels=("client",))

    assert again.name in result.loaded
    assert set(change_rows(bigquery)) == {first.name, archived.name}
    assert {row["source_object"] for row in loads_by_table(bigquery)["capture_change_details"]} == {archived.name}


def test_a_later_build_is_compared_with_the_newest_capture_of_the_one_before():
    archived = client_blob("20261209T020336Z", 6110175)
    again = client_blob("20261214T120000Z", 6110175, payload=with_zilean_cost(3), reconverted="true")
    later = client_blob("20261216T120000Z", 6150000, payload=with_zilean_cost(3))

    _, bigquery = run(FakeStorage([archived, again, later]), channels=("client",))

    assert change_rows(bigquery)[later.name]["data_changed"] is False


def test_captures_loaded_before_still_get_change_rows_once():
    loaded = client_blob("20261208T104030Z", 6086653)
    noted = client_blob("20261209T020336Z", 6110175)
    bigquery = FakeBigQuery({
        "FROM `proj.ref.loaded_captures`": [{"source_object": loaded.name, "channel": "live"},
                                           {"source_object": noted.name, "channel": "live"}],
        "FROM `proj.ref.capture_changes`": [{"source_object": noted.name}],
    })

    result, bigquery = run(FakeStorage([loaded, noted]), bigquery, channels=("client",))

    assert result.loaded == []
    assert list(change_rows(bigquery)) == [loaded.name]


def test_community_dragon_captures_get_no_change_row():
    result, bigquery = run(FakeStorage([data_blob("20261116T000000Z")]))
    assert result.changes_recorded == []
    assert "capture_changes" not in loads_by_table(bigquery)


def test_a_capture_that_cant_be_compared_is_left_for_the_next_run():
    broken = client_blob("20261208T104030Z", 6086653, payload={"not": "cdragon"})
    good = client_blob("20261209T020336Z", 6110175)

    result, bigquery = run(FakeStorage([broken, good]), channels=("client",))

    assert result.failed == [broken.name]
    assert list(change_rows(bigquery)) == [good.name]
