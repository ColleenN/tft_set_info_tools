"""Which champions must be unlocked before they appear in the shop, and what unlocks them.

The set's champions table (`DT_<set>_ChampionsTable`) flags locked champions.
A champion's asset imports its unlock quests (`DA_*_Unlock*`); each quest
holds its condition as localized text with `<TFTCurveTable row="..."/>`
placeholders, filled from the curve table the quest imports. A champion
with several quests needs all of them done.
"""

from __future__ import annotations

import re
import struct

from tft_set_info_tools.unreal.assets import ExtractedFiles, TftAsset, package_path
from tft_set_info_tools.unreal.curves import Keys, read_curve_table
from tft_set_info_tools.unreal.locres import LocresFile
from tft_set_info_tools.unreal.textkeys import find_named_text_references, find_text_references
from tft_set_info_tools.unreal.zen import ZenPackage

ROW_COUNT_OFFSET = 12
ROW_HEADER = b"\x80\x0d\x02"
ROW_HEADER_SIZE = 11
# A row is its name, four fixed fields, then a counted list that's empty unless the champion is locked.
UNLOCKS_OFFSET = 24
QUEST_PATTERN = re.compile(r"^DA_\w+_Unlock")
CURVE_PATTERN = re.compile(r'<TFTCurveTable row="([^"]+)"[^>]*/>')
TAG_PATTERN = re.compile(r"<[^>]*>")
QUEST_SEPARATOR = "; "


def locked_champions(data: bytes) -> set[str]:
    """The api names of the champions a champions table marks as locked.

    Raises ValueError when a row doesn't start where the layout says it should.
    """
    package = ZenPackage(data)
    body = package.body
    rows_n, = struct.unpack_from("<I", body, ROW_COUNT_OFFSET)
    pos = ROW_COUNT_OFFSET + 4
    locked = set()
    for _ in range(rows_n):
        if body[pos:pos + len(ROW_HEADER)] != ROW_HEADER:
            raise ValueError(f"no champions table row at offset {pos}")
        pos += ROW_HEADER_SIZE
        index, = struct.unpack_from("<I", body, pos)
        unlocks, = struct.unpack_from("<I", body, pos + UNLOCKS_OFFSET)
        if unlocks:
            locked.add(package.names[index])
        pos += UNLOCKS_OFFSET + 4 + 4 * unlocks
    return locked


def render(text: str, values: dict[str, Keys]) -> str:
    """Fill curve placeholders with each row's first value and drop icons and other markup."""

    def value(m: re.Match[str]) -> str:
        keys = values.get(m.group(1))
        if not keys:
            raise ValueError(f"no curve row {m.group(1)!r} for {text!r}")
        return f"{keys[0][1]:g}"

    text = TAG_PATTERN.sub("", CURVE_PATTERN.sub(value, text))
    return " ".join(text.split())


def quest_condition(data: bytes, strings: LocresFile, values: dict[str, Keys]) -> str | None:
    """A quest's condition: its text that isn't a progress counter (`{Value}/{RequiredValue}`)."""
    refs = find_text_references(data) + find_named_text_references(data)
    texts = [strings.get(r.key, r.namespace) or r.source for r in refs]
    condition = next((t for t in texts if "{" not in t), None)
    return render(condition, values) if condition else None


def unlock_conditions(files: ExtractedFiles, assets: list[TftAsset], strings: LocresFile,
                      set_number: int) -> dict[str, str | None]:
    """{api name: condition} for the set's locked champions, None where no quest text was found."""
    paths = files.find(f"*/DT_{set_number}_ChampionsTable.uasset")
    if not paths:
        raise FileNotFoundError(f"DT_{set_number}_ChampionsTable.uasset is not among the extracted files")
    locked = locked_champions(files.read(paths[0]))
    # References don't always match the folders' case.
    packages = {package_path(p).lower(): p for p in files.find(f"*/Set_{set_number}/Content/*.uasset")}

    def read(package: str) -> bytes | None:
        path = packages.get(package.lower())
        return files.read(path) if path else None

    conditions: dict[str, str | None] = {}
    for asset in assets:
        if asset.kind != "Champion" or asset.api_name not in locked:
            continue
        texts = []
        for quest in (p for p in asset.imports if QUEST_PATTERN.match(p.rsplit("/", 1)[1])):
            data = read(quest)
            if data is None:
                continue
            curve = next((n for n in ZenPackage(data).names if n.startswith("/") and "/CT_" in n), None)
            table = read(curve) if curve else None
            text = quest_condition(data, strings, read_curve_table(table) if table else {})
            if text:
                texts.append(text.rstrip("."))
        conditions[asset.api_name] = QUEST_SEPARATOR.join(texts) or None
    return conditions
