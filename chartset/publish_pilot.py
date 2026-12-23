"""Puts the Coast Pilot's new file in the set's release, and in its list only once what GitHub holds is known to be good.

build_set.py writes OUT/set.tsv with the Coast Pilot's row of the set before, or none, and OUT/set-with-pilot.tsv with the
new file's row. This uploads the file, downloads it back, checks it against that row, and then makes the second list the set's.
Whatever fails, OUT/set.tsv stays as it was, so the charts are published all the same.

  python publish_pilot.py --tag TAG --out OUT --problems FILE

Exit code 0 when the new file is listed or there is none, 1 when it is left out; FILE then says why.
"""
import argparse
import os
import shutil
import sqlite3
import subprocess
import sys

import build_set

FORM = 1  # PRAGMA user_version, as build_pilot.py writes it and the app reads it


def gh(*args):
    subprocess.run(["gh", *args], check=True, timeout=300)


def check(path, row):
    """Raises when the file is not the one the row names, or would not open in the app."""
    if os.path.getsize(path) != int(row["bytes"]) or build_set.sha256(path) != row["sha256"]:
        raise ValueError("the file GitHub gives back is not the one that was made")
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != FORM or db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("the file is damaged or of another form")
        entries = db.execute("SELECT count(*) FROM entry").fetchone()[0]
        whole = db.execute("SELECT count(*) FROM entry WHERE ord IN (SELECT entry FROM passage) AND ord IN (SELECT entry FROM rectangle)").fetchone()[0]
        if entries == 0 or whole != entries:
            raise ValueError(f"{entries - whole} of {entries} entries have no text or no place")
    finally:
        db.close()


def publish(tag, out, run=gh):
    listed = os.path.join(out, "set-with-pilot.tsv")
    if not os.path.exists(listed):
        return
    with open(listed, encoding="utf-8") as f:
        row = build_set.read_set(f.read())[1][build_set.PILOT]
    fault = build_set.row_fault(row)
    if fault:
        raise ValueError(f"its row is not one the app reads: {fault}")
    if row["release"] != tag:
        raise ValueError(f"its row names the release {row['release']}, not {tag}")
    back = os.path.join(out, "back")
    shutil.rmtree(back, ignore_errors=True)
    os.makedirs(back)
    run("release", "upload", tag, os.path.join(out, "assets", row["asset"]), "--clobber")
    run("release", "download", tag, "--pattern", row["asset"], "--dir", back)
    check(os.path.join(back, row["asset"]), row)
    os.replace(listed, os.path.join(out, "set.tsv"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--problems", required=True)
    a = ap.parse_args()
    try:
        publish(a.tag, a.out)
        return 0
    except Exception as e:
        print("the Coast Pilot's file is not listed:", type(e).__name__, e, file=sys.stderr)
        os.makedirs(os.path.dirname(a.problems) or ".", exist_ok=True)
        with open(a.problems, "w", encoding="utf-8") as f:
            f.write(f"The file was made and not published: {type(e).__name__}: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
