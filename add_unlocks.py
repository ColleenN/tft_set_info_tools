"""Add Set 19 unlock info to the newest hand-uploaded capture and upload the result as a new capture.

Run in Cloud Shell: python3 add_unlocks.py [BUCKET]

The new capture keeps the old one's object metadata, with captured-at,
sha256, size-bytes and cdragon-status updated. The old capture is left in place.
"""

import datetime
import gzip
import hashlib
import json
import re
import subprocess
import sys

BUCKET = sys.argv[1] if len(sys.argv) > 1 else "tft_infra_metadata"
FOLDER = f"gs://{BUCKET}/snapshots/cdragon/pbe-manual/"
CAPTURE = re.compile(r"/(\d{8}T\d{6}Z)_([^/]+\.gz)$")
SET = "19"
UNLOCKS = {
    "DA_AkaliKDA19": "12 unique star levels of K/DA without True Damage Akali unlocked",
    "DA_Akali_TrueDamage19": "Earn 320 True Damage Bling without K/DA Akali unlocked",
    "DA_Alistar19": "A Chain Vest equipped to a Caster or Marksman",
    "DA_Alune19": "4 unique Heartsteel or Prodigy champions",
    "DA_Aphelios19": "2-star Alune or Yone",
    "DA_Ashe19": "A Beach Pop champion with 2 items",
    "DA_BaronNashor19": "Collect all 5 members of Baron's ensemble; Deal 60000 damage with your strongest Malzahar",
    "DA_Evelynn19": "3 unique K/DA or Renegade champions",
    "DA_Gwen19": "Ionic Spark fans cheer 250 times",
    "DA_Janna19": "Earn 25 interest while fielding Xayah",
    "DA_Jinx19": "3 items on an Ionic Spark or Hitmaker champion",
    "DA_Kayle19": "4 unique Pentakill or Swiftstriker champions",
    "DA_Kobuko19": "2-star Ziggs with 1 item",
    "DA_LeeSin19": "Deal 40 player damage while fielding Xayah",
    "DA_Lulu19": "Have your Hyperpop champions cast 10 times with the trait active",
    "DA_Mordekaiser19": "9 unique star levels of Pentakill",
    "DA_Pyke19": "Have 85 or more gold at the end of combat",
    "DA_Rakan19": "Win 4 combats in a row at Level 8+; Lose 3 combats in a row at Level 8+",
    "DA_Samira19": "2 items on a Classical, Renegade, or Trickshot champion",
    "DA_SeraphineIndie19": "Reroll 4 times before Stage 2 Carousel",
    "DA_Smeech19": "Activate 8 or more non-unique traits",
    "DA_Sona19": "Collab champions are inspired 15 times during player combat",
    "DA_Taliyah19": "A champion of each cost starts in a Beach Pop hex",
    "DA_Teemo19": "Collect 900 Hyperpop Hype",
    "DA_Thresh19": "Enemies spend 275 seconds Captivated by Classical",
    "DA_Tibbers19": "2-star Annie holding 1 item",
    "DA_Tristana19": "Get 5 kills with Hyperpop active",
    "DA_Vayne19": "5 unique star levels of Rock or Trickshot",
    "DA_Vladimir19": "Only 1 champion in the 2 front rows of the battlefield",
    "DA_Wukong19": "Allies deal 25000 damage while fielding Xayah",
    "DA_Yasuo19": "6 unique star levels of True Damage or Slayer champions",
    "DA_Zac19": "5 unique Beach Pop or Juggernaut champions"
}


def gcloud(*args, binary=False):
    result = subprocess.run(["gcloud", "storage", *args], capture_output=True, check=False)
    if result.returncode:
        sys.exit(f"FAILED: gcloud storage {args[0]} {args[1] if len(args) > 1 else ''}")
    return result.stdout if binary else result.stdout.decode()


def newest_capture():
    """The newest capture in FOLDER, or else in any snapshots folder with "manual" in its name."""
    for target, recursive in [(FOLDER, []), (f"gs://{BUCKET}/snapshots/", ["-r"])]:
        listing = subprocess.run(["gcloud", "storage", "ls", *recursive, target],
                                 capture_output=True, text=True, check=False)
        captures = sorted((m.group(1), url, m.group(2)) for url in listing.stdout.split()
                          if (m := CAPTURE.search(url)) and "manual" in url.rsplit("/", 2)[-2]
                          and url.endswith(".json.gz"))
        if captures:
            return captures[-1]
    sys.exit(f"FAILED: no hand-uploaded capture found in gs://{BUCKET}/snapshots/")


def main():
    stamp, url, file_name = newest_capture()
    described = json.loads(gcloud("objects", "describe", url, "--format=json"))
    fields = dict(described.get("custom_fields") or described.get("metadata") or {})
    body = gcloud("cat", url, binary=True)
    data = json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)

    locked = {name.lower(): condition for name, condition in UNLOCKS.items()}
    entry = next(s for s in data["setData"] if str(s["number"]) == SET)
    found = set()
    for champions in (data["sets"][SET]["champions"], entry["champions"]):
        for champion in champions:
            name = champion["apiName"].lower()
            champion["unlockable"] = name in locked
            champion["unlockCondition"] = locked.get(name)
            if name in locked:
                found.add(name)
    missing = sorted(set(locked) - found)
    if missing:
        sys.exit(f"FAILED: {len(missing)} locked champions aren't in {url}; nothing uploaded")

    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    new_stamp, captured_at = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = json.dumps(data, ensure_ascii=False).encode()
    fields.update({"captured-at": captured_at, "sha256": hashlib.sha256(raw).hexdigest(),
                   "size-bytes": str(len(raw)), "cdragon-status": f"{captured_at} done"})
    local = f"{new_stamp}_{file_name}"
    with open(local, "wb") as f:
        f.write(gzip.compress(raw, mtime=0))
    with open("metadata.json", "w", encoding="utf-8") as f:
        json.dump(fields, f)
    metadata = ",".join(f"{k}={v}" for k, v in fields.items())
    if any("," in str(v) for v in fields.values()):
        sys.exit("FAILED: a metadata value has a comma; nothing uploaded")
    folder = url.rsplit("/", 1)[0] + "/"
    gcloud("cp", local, folder + local, f"--custom-metadata={metadata}")
    print(f"DONE: {len(found)} unlockable champions in {folder}{local}")


if __name__ == "__main__":
    main()
