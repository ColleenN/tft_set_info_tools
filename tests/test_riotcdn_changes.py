from tft_set_info_tools.riotcdn.changes import change_metadata, parse_cdragon_version, previous_capture


class Blob:
    def __init__(self, name, metadata):
        self.name = name
        self.metadata = metadata


class Bucket:
    def __init__(self, blobs):
        self.blobs = blobs

    def list_blobs(self, prefix=""):
        return [b for b in self.blobs if b.name.startswith(prefix)]


def capture(name, channel, version):
    return Blob(f"client/{name}_en_us.json.gz", {"channel": channel, "cdragon-version": version})


def test_parse_cdragon_version():
    assert parse_cdragon_version("19.1.6086653+rls-19.1.0.6086653") == ("19.1", 6086653)
    assert parse_cdragon_version("16.22.8348910+branch.releases-16-22.content.release") == ("16.22", 8348910)
    assert parse_cdragon_version(None) is None
    assert parse_cdragon_version("nonsense") is None


def test_previous_capture_is_the_highest_earlier_revision_on_the_channel():
    bucket = Bucket([
        capture("a", "live", "19.1.6064718+rls-19.1.0.6064718"),
        capture("b", "live", "19.1.6086653+rls-19.1.0.6086653"),
        capture("c", "live", "19.2.6120000+rls-19.2.0.6120000"),
        capture("d", "pbe", "19.2.6108524+rls-19.2.0.6108524"),
        Blob("client/e_en_us.json.gz", {"channel": "live"}),
    ])
    previous = previous_capture(bucket, "client", "live", 6110000)
    assert (previous.name, previous.patch, previous.revision) == ("client/b_en_us.json.gz", "19.1", 6086653)
    assert previous_capture(bucket, "client", "pbe", 6110000).revision == 6108524
    assert previous_capture(bucket, "client", "live", 6064718) is None


def test_change_metadata():
    record = {"new_patch": False, "data_changed": True, "changes": [{}, {}],
              "compared_with": {"cdragon_version": "19.1.6086653+rls-19.1.0.6086653"}}
    assert change_metadata(record, "gs://b/x/changes.json") == {
        "new-patch": "false", "data-changed": "true", "change-count": "2",
        "compared-with": "19.1.6086653+rls-19.1.0.6086653", "changes": "gs://b/x/changes.json",
    }
