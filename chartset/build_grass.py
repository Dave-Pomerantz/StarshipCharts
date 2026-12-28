"""Makes the eelgrass file for the chart set: the beds that Massachusetts has mapped, and the water its last round looked at.

  python build_grass.py --rounds last|all --work DIR --out DIR [--previous SET]

The state's environment department has mapped the beds in rounds, six by 2025, and one public service holds them all, a layer
for each round and one for the areas its last round looked at.

The switch: the repository's variable EELGRASS on GitHub, which the workflow reads. Not set, or off, no file is made and the set
lists none. With last, the file holds the beds of the last round alone. With all, it also holds each bed of an older round that
lies at least partly outside the areas. The app counts an older bed only there, so an old bed that the last round looked for and did
not find is not grass. The app needs no change for any of the three.

The state's terms, read on 27 Dec 2026 in the files MassGIS offers for download, are the reason for the switch. Of round 6, beds and
areas: "Permission is granted to copy and use the materials herein." Of each older round: "Use for other than display purposes
requires the consent of the MassDEP Wetlands Conservancy Program". Neither names publishing a copy, so the owner turns it on. A
round newer than ROUND is a fault, so that its terms are read before it is published.

An outline is thinned by no more than THIN. Writes OUT/eelgrass.db, a SQLite file with a column for each fact, OUT/date.txt, the
first day of the newest survey year, and OUT/problems.txt with what was wrong. Exit code 0 when the file is good, 3 when it is the
previous one byte for byte, 1 when a check failed: no file is then written, and the set keeps the one before. SET is the set.tsv
before, an address or a path. build_set.py --grass puts OUT's file in the set.
"""
import argparse
import json
import math
import os
import re
import sqlite3
import sys
import urllib.parse

import build_set

SERVICE = "https://arcgisserver.digital.mass.gov/arcgisserver/rest/services/AGOL/MassDepEelgrassMappingProject/FeatureServer"
FORM = 1  # the file's form, its user_version; the app reads only the form it knows
THIN = 0.6  # metres an outline may move, about 2 ft; the state's pictures place a bed within 3 m
ROUND = 6  # the last round whose terms were read: see above
PAGE = 500
LEAST_BEDS, LEAST_AREAS = 300, 5  # the last round had 588 beds and 8 areas on 25 Dec 2026; far fewer is a fault, not a survey
NOT_GRASS = ("freshwater",)
FILE = "eelgrass.db"

SCHEMA = """
CREATE TABLE area (id INTEGER PRIMARY KEY, name TEXT NOT NULL, year INTEGER NOT NULL);
CREATE TABLE bed (id INTEGER PRIMARY KEY, first_year INTEGER NOT NULL, last_year INTEGER NOT NULL, last_round INTEGER NOT NULL);
CREATE TABLE area_ring (id INTEGER PRIMARY KEY, area INTEGER NOT NULL REFERENCES area);
CREATE TABLE bed_ring (id INTEGER PRIMARY KEY, bed INTEGER NOT NULL REFERENCES bed);
CREATE TABLE area_point (ring INTEGER NOT NULL REFERENCES area_ring, ord INTEGER NOT NULL, lon_e6 INTEGER NOT NULL, lat_e6 INTEGER NOT NULL, PRIMARY KEY (ring, ord)) WITHOUT ROWID;
CREATE TABLE bed_point (ring INTEGER NOT NULL REFERENCES bed_ring, ord INTEGER NOT NULL, lon_e6 INTEGER NOT NULL, lat_e6 INTEGER NOT NULL, PRIMARY KEY (ring, ord)) WITHOUT ROWID;
"""


class Problem(Exception):
    """A check that failed, in words for the issue."""


def ask(path, fetch, **query):
    answer = json.loads(fetch(f"{SERVICE}{path}?{urllib.parse.urlencode({**query, 'f': 'json'})}"))
    if "error" in answer:
        raise Problem(f"the state's service answers {path or 'the service'} with a fault: {answer['error']}")
    return answer


def layers(fetch):
    """The rounds' layers, oldest first, and the layer of the last round's areas, by their names."""
    rounds, areas = [], []
    for layer in ask("", fetch).get("layers", []):
        name = re.sub(r"\s+", " ", layer["name"])
        phase = re.match(r"Phase (\d+):", name)
        if not phase:
            continue
        if "Project Areas" in name:
            areas.append((int(phase.group(1)), layer["id"]))
            continue
        years = re.search(r"(\d{4})(?:\s*[-/]\s*(\d{4}|\d{2}))?\s*$", name)
        if not years:
            raise Problem(f"the layer's years are not in its name: {name}")
        first = int(years.group(1))
        last = years.group(2)
        last = first if last is None else int(last) if len(last) == 4 else first // 100 * 100 + int(last)
        rounds.append((int(phase.group(1)), layer["id"], first, last))
    rounds.sort()
    if not rounds or not areas or max(areas)[0] != rounds[-1][0]:
        raise Problem(f"the areas of the last round are not there: rounds {[r[0] for r in rounds]}, areas {[a[0] for a in areas]}")
    return rounds, max(areas)[1]


def features(layer, fetch):
    """Every feature of a layer, in the state's own order, however many pages it takes; a page missing is a fault."""
    count = ask(f"/{layer}/query", fetch, where="1=1", returnCountOnly="true").get("count")
    found, seen = [], set()
    while len(found) < (count or 0):
        page = ask(f"/{layer}/query", fetch, where="1=1", outFields="*", outSR=4326, geometryPrecision=7, orderByFields="OBJECTID",
                   resultOffset=len(found), resultRecordCount=PAGE).get("features", [])
        if not page:
            break
        for f in page:
            number = f["attributes"]["OBJECTID"]
            if number in seen:
                raise Problem(f"layer {layer} gives feature {number} twice")
            seen.add(number)
        found += page
    if count is None or len(found) != count:
        raise Problem(f"layer {layer} says it has {count} features and gives {len(found)}")
    return found


def rings(feature):
    out = []
    for ring in (feature.get("geometry") or {}).get("rings", []):
        points = [(float(p[0]), float(p[1])) for p in ring]
        if not all(math.isfinite(x) and math.isfinite(y) and -74 < x < -69 and 40 < y < 44 for x, y in points):
            raise Problem(f"feature {feature['attributes'].get('OBJECTID')} has a point outside Massachusetts")
        if len(points) >= 4:
            out.append(points)
    return out


def thin(ring, most=THIN):
    """The ring with every point left out that moves its line by no more than <most> metres; the first and the last stay the same place."""
    across = math.cos(math.radians(ring[0][1])) * 111320
    p = [((x - ring[0][0]) * across, (y - ring[0][1]) * 111320) for x, y in ring]
    far = max(range(len(p)), key=lambda i: p[i][0] ** 2 + p[i][1] ** 2)
    keep, todo = {0, far, len(p) - 1}, [(0, far), (far, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        dx, dy = p[b][0] - p[a][0], p[b][1] - p[a][1]
        length = dx * dx + dy * dy
        worst, at = most, None
        for i in range(a + 1, b):
            x, y = p[i][0] - p[a][0], p[i][1] - p[a][1]
            t = min(1, max(0, (x * dx + y * dy) / length)) if length else 0
            off = math.hypot(x - t * dx, y - t * dy)
            if off > worst:
                worst, at = off, i
        if at is not None:
            keep.add(at)
            todo += [(a, at), (at, b)]
    out = [(round(ring[i][0] * 1e6), round(ring[i][1] * 1e6)) for i in sorted(keep)]
    return out if len(set(out)) >= 3 else None


def within(x, y, shape):
    """Whether a place is inside a shape's rings; a ring inside another is a hole."""
    inside = False
    for ring in shape:
        for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


def outside_somewhere(shape, areas):
    """Whether any corner of the shape lies outside every area."""
    boxed = [(min(p[0] for r in a for p in r), min(p[1] for r in a for p in r), max(p[0] for r in a for p in r), max(p[1] for r in a for p in r), a) for a in areas]
    return any(not any(w <= x <= e and s <= y <= n and within(x, y, a) for w, s, e, n, a in boxed) for ring in shape for x, y in ring)


def make(path, fetch, older):
    """Writes the file, with the older rounds' beds where <older> asks for them, and returns the newest survey year."""
    rounds, areas_layer = layers(fetch)
    if rounds[-1][0] != ROUND:
        raise Problem(f"the state's last round is {rounds[-1][0]}, not {ROUND}: read its terms of use before it is published")
    areas = [(f["attributes"], rings(f)) for f in features(areas_layer, fetch)]
    areas = [(a, r) for a, r in areas if r]
    if len(areas) < LEAST_AREAS:
        raise Problem(f"the last round has only {len(areas)} areas")
    shapes = [r for _, r in areas]
    beds = []
    for number, layer, first, last in rounds if older else rounds[-1:]:
        newest = number == ROUND
        kept = 0
        for f in features(layer, fetch):
            a = f["attributes"]
            if any(w in str(a.get("HABITAT") or "").lower() for w in NOT_GRASS):
                continue
            shape = rings(f)
            if not shape or not newest and not outside_somewhere(shape, shapes):
                continue
            year = int(a["YEAR"]) if a.get("YEAR") else None
            beds.append((year or first, year or last, int(newest), shape))
            kept += 1
        if newest and kept < LEAST_BEDS:
            raise Problem(f"the last round has only {kept} beds")
        build_set.log(f"round {number}, {first} to {last}: {kept} beds kept")
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA)
        db.execute(f"PRAGMA user_version = {FORM}")

        def write(table, owner, shape):
            left = 0
            for ring in shape:
                points = thin(ring)
                if points is None:
                    continue
                number = db.execute(f"INSERT INTO {table}_ring ({table}) VALUES (?)", (owner,)).lastrowid
                db.executemany(f"INSERT INTO {table}_point VALUES (?, ?, ?, ?)", [(number, i, x, y) for i, (x, y) in enumerate(points)])
                left += 1
            return left

        for i, (a, shape) in enumerate(areas, 1):
            db.execute("INSERT INTO area VALUES (?, ?, ?)", (i, str(a.get("STUDY_AREA") or ""), int(a["YEAR"])))
            write("area", i, shape)
        number = 0
        for first, last, newest, shape in beds:
            number += 1
            db.execute("INSERT INTO bed VALUES (?, ?, ?, ?)", (number, first, last, newest))
            if write("bed", number, shape) == 0:
                db.execute("DELETE FROM bed WHERE id = ?", (number,))
                number -= 1
        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    return max(last for _, last, _, _ in beds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", required=True, choices=("last", "all"))
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous", default="")
    a = ap.parse_args()
    return run(a.work, a.out, a.previous, build_set.fetch, a.rounds == "all")


def run(work, out, previous, fetch, older):
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    made = os.path.join(work, FILE)
    try:
        year = make(made, fetch, older)
        digest = build_set.sha256(made)
        try:
            old = build_set.previous_set(previous)[1].get(build_set.GRASS)
        except Exception as e:  # the list before is only read to say that nothing changed
            build_set.log("the set before was not read:", type(e).__name__, e)
            old = None
        with open(os.path.join(out, "date.txt"), "w", encoding="utf-8") as f:
            f.write(f"{year}-01-01\n")
        os.replace(made, os.path.join(out, FILE))
        build_set.log(f"the eelgrass file: {os.path.getsize(os.path.join(out, FILE)) / 1e6:.1f} MB, newest survey {year}")
        return 3 if old and old["sha256"] == digest else 0
    except Exception as e:
        print("the eelgrass file was not made:", type(e).__name__, e, file=sys.stderr)
        with open(os.path.join(out, "problems.txt"), "w", encoding="utf-8") as f:
            f.write(f"The state's eelgrass map was not made into a file: {type(e).__name__}: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
