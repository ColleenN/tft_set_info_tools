import gzip
import json

import pytest

from tft_set_info_tools.loaders.metatft.captures import (
    DETAIL,
    OVERVIEW,
    detail_row,
    list_metatft_captures,
    overview_rows,
    parse_document,
)

PATH = "snapshots/metatft-early-comps"


def stats(count=100):
    return {"matchup_count": count, "matchup_winrate": 0.5, "final_place_avg": 4.2, "avg_hp": None}


def comp(cluster, **extra):
    return {
        "cluster": cluster,
        "name": "DA_Annie19,DA_Lux19",
        "units": {"DA_Annie19": {"2-star": stats()}},
        "stats": stats(),
        "latest_stats": stats(50),
        "forwards_links": [1.5, 0],
        "forwards_link_void": 2.0,
        **extra,
    }


def document(**fields):
    return {
        "tft_set": "TFTSet19",
        "clustering_id": 2866,
        "clustering_created_at": "2026-12-04T22:08:33.338Z",
        "lastUpdated": 1796429364159,
        "sampleSize": 172810,
        "latestPatchSampleSize": 172810,
        **fields,
    }


def overview(comps_per_stage=2):
    return document(
        comps_overview={
            f"stage-{stage}": {
                "comps": [comp(str(i)) for i in range(comps_per_stage)],
                "stats": stats(1000),
                "latest_stats": stats(900),
            }
            for stage in (2, 3)
        }
    )


def detail(cluster="0", **extra):
    return document(comps_full=comp(cluster, items={"DA_RedBuff": stats()}, ranks={"GOLD": stats()}, **extra))


class FakeBlob:
    def __init__(self, name, payload, metadata=None):
        self.name = name
        self.metadata = metadata
        self._content = gzip.compress(json.dumps(payload).encode())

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

        return FakeBucket()


def overview_copy(stamp, payload=None, channel="live"):
    return FakeBlob(f"{PATH}/{channel}/overview/{stamp}_comps_overview.gz", payload or overview(), {"channel": channel})


def detail_copy(stamp, stage=3, cluster="0", payload=None, channel="live"):
    return FakeBlob(
        f"{PATH}/{channel}/stage-{stage}/{cluster}/{stamp}_comps_full.gz",
        payload or detail(cluster),
        {"channel": channel, "stage": str(stage)},
    )


def captures_of(*blobs):
    return list_metatft_captures(FakeStorage(blobs), "bucket", PATH)


def parsed(blob):
    [capture] = captures_of(blob)
    return capture, blob.download_as_bytes()


def test_lists_overview_and_comp_copies_oldest_first():
    captures = captures_of(
        detail_copy("20261205T000000Z", stage=4, cluster="7"),
        overview_copy("20261204T000000Z", channel="pbe"),
        FakeBlob(f"{PATH}/live/stray.json", {}),
    )
    assert [(c.kind, c.channel, c.stage) for c in captures] == [(OVERVIEW, "pbe", None), (DETAIL, "live", 4)]
    assert captures[0].captured_at.isoformat() == "2026-12-04T00:00:00+00:00"


def test_overview_has_one_row_per_comp_with_its_stage():
    capture, content = parsed(overview_copy("20261204T000000Z"))
    rows = overview_rows(capture, content)

    assert [(row["stage"], row["cluster"]) for row in rows] == [(2, "0"), (2, "1"), (3, "0"), (3, "1")]
    row = rows[0]
    assert row["channel"] == "live"
    assert row["tft_set"] == "TFTSet19"
    assert row["clustering_id"] == 2866
    assert row["last_updated"].isoformat() == "2026-12-05T00:09:24.159000+00:00"
    assert row["stage_stats"]["matchup_count"] == 1000
    assert row["units"] == {"DA_Annie19": {"2-star": stats()}}
    assert row["backwards_links"] is None
    assert row["extra"] is None
    assert row["source_object"] == capture.object_name


def test_detail_keeps_unknown_fields_in_extra():
    capture, content = parsed(detail_copy("20261204T000000Z", payload=detail(new_split={"a": 1})))
    row = detail_row(capture, content)

    assert row["stage"] == 3
    assert row["items"] == {"DA_RedBuff": stats()}
    assert row["ranks"] == {"GOLD": stats()}
    assert row["servers"] is None
    assert row["extra"] == {"new_split": {"a": 1}}


def test_error_bodies_are_rejected():
    with pytest.raises(ValueError, match="Unknown tft_set"):
        parse_document(json.dumps({"error": "Unknown tft_set 'TFTSet20'"}).encode())


def test_overview_without_comps_is_rejected():
    capture, content = parsed(overview_copy("20261204T000000Z", payload=document()))
    with pytest.raises(ValueError, match="comps_overview"):
        overview_rows(capture, content)


class TestLoadEarlyComps:
    @pytest.fixture(autouse=True)
    def _needs_bigquery(self):
        pytest.importorskip("google.cloud.bigquery")

    def run(self, storage, bigquery=None):
        from tests.test_bigquery import FakeClient as FakeBigQuery
        from tft_set_info_tools.loaders.metatft.run import load_early_comps

        bigquery = bigquery or FakeBigQuery()
        return load_early_comps(storage, bigquery, "bucket", "ref", PATH), bigquery

    def test_creates_both_tables_with_json_columns(self):
        _, bigquery = self.run(FakeStorage([]))

        by_id = {table.table_id: table for table in bigquery.created}
        assert set(by_id) == {"metatft_comps", "metatft_comp_details"}
        details = {field.name: field.field_type for field in by_id["metatft_comp_details"].schema}
        assert details["items"] == "JSON"
        assert details["clustering_id"] == "INT64"

    def test_loads_overview_and_comp_rows_into_their_tables(self):
        storage = FakeStorage([overview_copy("20261204T000000Z"), detail_copy("20261204T000100Z")])

        result, bigquery = self.run(storage)

        assert len(result.loaded) == 2
        loads = {destination: rows for destination, rows, _ in bigquery.loads}
        assert len(loads["proj.ref.metatft_comps"]) == 4
        [detail_row] = loads["proj.ref.metatft_comp_details"]
        assert detail_row["cluster"] == "0"
        assert detail_row["captured_at"] == "2026-12-04T00:01:00+00:00"
        assert detail_row["last_updated"] == "2026-12-05T00:09:24.159000+00:00"
        assert detail_row["loaded_at"]

    def test_skips_copies_already_loaded(self):
        from tests.test_bigquery import FakeClient as FakeBigQuery

        loaded = overview_copy("20261204T000000Z")
        new = detail_copy("20261204T000100Z")
        bigquery = FakeBigQuery({"UNION DISTINCT": [{"source_object": loaded.name}]})

        result, bigquery = self.run(FakeStorage([loaded, new]), bigquery)

        assert result.loaded == [new.name]

    def test_a_bad_copy_is_left_out_and_the_rest_still_load(self):
        bad = detail_copy("20261204T000000Z", cluster="1", payload={"error": "Current TFTSet19 clustering is 2866 not 1."})
        good = detail_copy("20261204T000100Z")

        result, bigquery = self.run(FakeStorage([bad, good]))

        assert result.failed == [bad.name]
        assert [row["source_object"] for _, rows, _ in bigquery.loads for row in rows] == [good.name]

    def test_batches_keep_each_copys_rows_together(self, monkeypatch):
        from tft_set_info_tools.loaders.metatft import run

        monkeypatch.setattr(run, "COPIES_PER_LOAD", 1)
        storage = FakeStorage([overview_copy("20261204T000000Z"), overview_copy("20261205T000000Z")])

        _, bigquery = self.run(storage)

        assert [len(rows) for _, rows, _ in bigquery.loads] == [4, 4]


def test_load_metatft_reads_settings_from_the_env_file(tmp_path, monkeypatch):
    from tft_set_info_tools.scripts import load_metatft
    from tft_set_info_tools.scripts.cli import main

    for var in (load_metatft.BUCKET_ENV_VAR, load_metatft.DATASET_ENV_VAR, load_metatft.PATH_ENV_VAR):
        monkeypatch.delenv(var, raising=False)
    env_file = tmp_path / "metatft.env"
    env_file.write_text(f"{load_metatft.BUCKET_ENV_VAR}=bucket\n{load_metatft.DATASET_ENV_VAR}=tft_reference\n")
    seen = []
    monkeypatch.setattr(load_metatft, "load", seen.append)

    assert main(["--env-file", str(env_file), "load", "metatft"]) == 0
    assert seen == [load_metatft.MetaTFTLoadConfig("bucket", "tft_reference", PATH)]
