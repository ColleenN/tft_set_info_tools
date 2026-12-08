import io
import os

import pytest

from tests.unreal_builders import KEY, PakSpec, build_iostore, build_pak
from tft_set_info_tools.unreal import IoStoreReader, PakFile, open_container

DATA = [bytes([i]) * (150 + 37 * i) for i in range(6)]
FILES = [(f"TFT/Content/file{i}.uasset", data) for i, data in enumerate(DATA)]


class RecordingFile(io.BytesIO):
    def __init__(self, data: bytes, path: str, log: list):
        super().__init__(data)
        self.path = path
        self.log = log

    def read(self, size=-1):
        start = self.tell()
        data = super().read(size)
        self.log.append((self.path, start, len(data)))
        return data


class Opener:
    """Opens a container's files from memory, logging every read."""

    def __init__(self, folder):
        self.files = {str(p): p.read_bytes() for p in folder.iterdir()}
        self.log = []

    def __call__(self, path):
        return RecordingFile(self.files[path], path, self.log)


def within(reads, ranges):
    for path, start, length in reads:
        if not length:
            continue
        if not any(start >= s and start + length <= s + n for s, n in ranges.get(path, [])):
            return False
    return True


@pytest.mark.parametrize("options", [
    {},
    {"compress": False},
    {"key": KEY},
    {"compress": False, "partition_size": 400},
    {"compress": False, "key": KEY, "partition_size": 400},
])
def test_iostore_extracts_through_an_opener_reading_only_its_ranges(tmp_path, options):
    utoc = tmp_path / "pakchunk1-WindowsClient.utoc"
    build_iostore(utoc, FILES, **options)
    opener = Opener(tmp_path)
    container = open_container(str(utoc), aes_key=KEY if "key" in options else None, opener=opener)
    assert isinstance(container, IoStoreReader)
    wanted = container.find("*/file1.*", "*/file4.*")
    ranges = container.read_ranges(wanted)
    assert all(not os.path.basename(p).endswith(".utoc") for p in ranges)
    opener.log.clear()
    container.extract(tmp_path / "out", wanted)
    assert within(opener.log, ranges)
    assert (tmp_path / "out/TFT/Content/file1.uasset").read_bytes() == DATA[1]
    assert (tmp_path / "out/TFT/Content/file4.uasset").read_bytes() == DATA[4]


def test_iostore_ranges_name_each_partition(tmp_path):
    utoc = tmp_path / "pakchunk1-WindowsClient.utoc"
    build_iostore(utoc, FILES, compress=False, partition_size=400)
    container = open_container(str(utoc), opener=Opener(tmp_path))
    names = {os.path.basename(p) for p in container.read_ranges(container.entries)}
    assert "pakchunk1-WindowsClient.ucas" in names
    assert "pakchunk1-WindowsClient_s1.ucas" in names


@pytest.mark.parametrize("spec_options", [{}, {"method": "Zlib"}, {"encrypted": True}, {"method": "Zlib", "encrypted": True}])
def test_pak_extracts_through_an_opener_reading_only_its_ranges(tmp_path, spec_options):
    pak = tmp_path / "pakchunk0-WindowsClient.pak"
    build_pak(pak, [PakSpec(path, data, **spec_options) for path, data in FILES], key=KEY, block_size=128)
    opener = Opener(tmp_path)
    container = open_container(str(pak), aes_key=KEY, opener=opener)
    assert isinstance(container, PakFile)
    wanted = container.find("*/file2.*", "*/file5.*")
    ranges = container.read_ranges(wanted)
    opener.log.clear()
    container.extract(tmp_path / "out", wanted)
    assert within(opener.log, ranges)
    assert (tmp_path / "out/TFT/Content/file5.uasset").read_bytes() == DATA[5]


def test_no_entries_need_no_ranges(tmp_path):
    pak = tmp_path / "a.pak"
    build_pak(pak, [PakSpec(path, data) for path, data in FILES])
    assert PakFile(str(pak)).read_ranges([]) == {}
