"""Puts a new file that joins the set apart from the charts, the Coast Pilot's or the eelgrass map, in the set's release, and in
its list only once what GitHub holds is known to be good.

build_set.py writes OUT/set.tsv with the file's row of the set before, or none, and OUT/set-with-KIND.tsv with the new file's
row. This uploads the file, downloads it back, checks it against that row, and then puts the row in the set's list. Whatever
fails, OUT/set.tsv stays as it was, so the charts are published all the same, and so is the other of the two.

  python publish_apart.py --kind KIND --tag TAG --out OUT --problems FILE

Exit code 0 when the new file is listed or there is none, 1 when it is left out; FILE then says why.
"""
import argparse
import os
import shutil
import sqlite3
import subprocess
import sys

import build_set

FORM = 1  # PRAGMA user_version, as each file is written with it and the app reads it


def gh(*args):
    subprocess.run(["gh", *args], check=True, timeout=300)


def pilot_fault(db):
    entries = db.execute("SELECT count(*) FROM entry").fetchone()[0]
    whole = db.execute("SELECT count(*) FROM entry WHERE ord IN (SELECT entry FROM passage) AND ord IN (SELECT entry FROM rectangle)").fetchone()[0]
    return f"{entries - whole} of {entries} entries have no text or no place" if entries == 0 or whole != entries else None


def grass_fault(db):
    for table in ("area", "bed"):
        shapes = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        whole = db.execute(f"SELECT count(DISTINCT r.{table}) FROM {table}_ring r WHERE (SELECT count(*) FROM {table}_point p WHERE p.ring = r.id) >= 4").fetchone()[0]
        if shapes == 0 or whole != shapes:
            return f"{shapes - whole} of {shapes} {table}s have no outline"
    return None


FAULTS = {build_set.PILOT: pilot_fault, build_set.GRASS: grass_fault}


def check(key, path, row):
    """Raises when the file is not the one the row names, or would not open in the app."""
    if os.path.getsize(path) != int(row["bytes"]) or build_set.sha256(path) != row["sha256"]:
        raise ValueError("the file GitHub gives back is not the one that was made")
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != FORM or db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("the file is damaged or of another form")
        fault = FAULTS[key](db)
        if fault:
            raise ValueError(fault)
    finally:
        db.close()


def put_in(path, row):
    """Puts the row in the list in place of the one of its kind and name, in the list's order."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    head = next(i for i, line in enumerate(lines) if line.startswith("kind\t")) + 1
    rows = [line for line in lines[head:] if line.split("\t")[:2] != [row["kind"], row["name"]]]
    rows.append("\t".join(row[c] for c in build_set.COLUMNS))
    rows.sort(key=lambda line: line.split("\t")[:2])
    with open(path + ".new", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines[:head] + rows) + "\n")
    os.replace(path + ".new", path)


def publish(tag, out, run=gh, key=build_set.PILOT):
    listed = os.path.join(out, f"set-with-{key[0]}.tsv")
    if not os.path.exists(listed):
        return
    with open(listed, encoding="utf-8") as f:
        row = build_set.read_set(f.read())[1][key]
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
    check(key, os.path.join(back, row["asset"]), row)
    put_in(os.path.join(out, "set.tsv"), row)
    os.remove(listed)


def main():
    kinds = {key[0]: key for key in build_set.APART}
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True, choices=sorted(kinds))
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--problems", required=True)
    a = ap.parse_args()
    key = kinds[a.kind]
    try:
        publish(a.tag, a.out, key=key)
        return 0
    except Exception as e:
        print(build_set.APART[key][0], "is not listed:", type(e).__name__, e, file=sys.stderr)
        os.makedirs(os.path.dirname(a.problems) or ".", exist_ok=True)
        with open(a.problems, "w", encoding="utf-8") as f:
            f.write(f"The file was made and not published: {type(e).__name__}: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
