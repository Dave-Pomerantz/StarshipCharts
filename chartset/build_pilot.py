"""Makes the Coast Pilot's file for the chart set: NOAA's text of 9 chapters, joined to our list of entries.

  python build_pilot.py --work DIR --out DIR [--previous SET]

The list is in pilot/: entries.tsv (its order is the app's), rectangles.tsv, runs.tsv and tables.tsv, a title for each
table. A run is a stretch of the book's numbered paragraphs. NOAA's numbers can change, so a run is found by the opening
words of its first and last paragraphs, and its numbers only say which of several to take.

Writes OUT/coast-pilot.db, a SQLite file with a column for each fact, OUT/date.txt, the day NOAA last changed the
chapters, and OUT/problems.txt with what did not match. Exit code 0 when the file is good, 3 when its text is the same as
the previous file's, 1 when a check failed: no file is then written, and the set keeps the one before. SET is the set.tsv
before, an address or a path; the previous file is the one it lists. build_set.py --pilot puts OUT's file in the set.
"""
import argparse
import csv
import difflib
import email.utils
import io
import os
import re
import sqlite3
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import build_set

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://nauticalcharts.noaa.gov/publications/coast-pilot/files/"
FORM = 1  # the file's form, its user_version; the app reads only the form it knows
OPENING = 10  # words of a paragraph that a run is found by
ALIKE, NEAR = 0.8, 40  # an opening NOAA reworded a little, and how far from its expected number it is looked for
HEADING, PARAGRAPH, GAP, TABLE = "heading", "paragraph", "gap", "table"

SCHEMA = """
CREATE TABLE book (number INTEGER PRIMARY KEY, edition TEXT NOT NULL, year TEXT NOT NULL, source_date TEXT NOT NULL);
CREATE TABLE region (ord INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE entry (ord INTEGER PRIMARY KEY, region INTEGER NOT NULL REFERENCES region, name TEXT NOT NULL, book INTEGER NOT NULL REFERENCES book);
CREATE TABLE rectangle (entry INTEGER NOT NULL REFERENCES entry, south REAL NOT NULL, north REAL NOT NULL, west REAL NOT NULL, east REAL NOT NULL);
CREATE TABLE picture (id INTEGER PRIMARY KEY, width INTEGER NOT NULL, height INTEGER NOT NULL, png BLOB NOT NULL);
CREATE TABLE passage (entry INTEGER NOT NULL REFERENCES entry, ord INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, picture INTEGER REFERENCES picture, PRIMARY KEY (entry, ord)) WITHOUT ROWID;
"""


class Problem(Exception):
    """A check that failed, in words for the issue."""


def words(text):
    return re.sub(r"\s+", " ", text).strip()


def opening(item):
    return " ".join(item["text"].split()[:OPENING])


def read_tsv(name):
    with open(os.path.join(HERE, "pilot", name), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def read_chapter(xml):
    """The chapter's edition and year, and its numbered headings, paragraphs and tables in the book's order."""
    root = ET.fromstring(xml)
    book = root if root.get("Edition") else next(x for x in root.iter() if x.get("Edition"))
    items = {}
    for x in root.iter():
        if x.tag == "table_detail":
            n = x.get("Para_No") or ""
            if n.isdigit():
                items[int(n)] = {"kind": TABLE, "text": x.get("TableTag") or "", "file": x.get("OriginalFile")}
        elif x.tag in ("paragraph", "paragraphHeader"):
            n = (x.findtext("paraIndex") or "").strip("() \n")
            if not n.isdigit():
                continue
            body = x.find("paraText") if x.tag == "paragraph" else x
            text = words("".join(body.itertext())) if body is not None else ""
            text = re.sub(r"^\(\d+\)\s*", "", text)
            if text:
                items[int(n)] = {"kind": PARAGRAPH if x.tag == "paragraph" else HEADING, "text": text}
    return book.get("Edition"), book.get("Year"), dict(sorted(items.items()))


def find(items, start, near, notes, where):
    """The number of the paragraph that opens with start, the nearest to near; or the one there, reworded a little."""
    same = [n for n, i in items.items() if opening(i) == start]
    if same:
        return min(same, key=lambda n: abs(n - near))
    alike = [(difflib.SequenceMatcher(None, opening(i), start, autojunk=False).ratio(), -abs(n - near), n)
             for n, i in items.items() if abs(n - near) <= NEAR]
    best = max(alike, default=(0, 0, 0))
    if best[0] < ALIKE:
        raise Problem(f"{where}: no paragraph near {near} opens with \"{start}\"")
    notes.append(f"{where}: \"{start}\" is now \"{opening(items[best[2]])}\", paragraph {best[2]}")
    return best[2]


def find_run(items, run, shift, notes, where):
    """The first and last numbers of a run. A run that opens with a heading is found by its first paragraph as well,
    since a heading such as Dangers comes many times in a chapter."""
    first, last = int(run["first"]), int(run["last"])
    if run["text_opening"]:
        text = find(items, run["text_opening"], int(run["text_first"]) + shift, notes, where)
        before = [n for n in items if n < text]
        steps = int(run["headings"])
        a = before[-steps] if steps <= len(before) else 0
        if not a or items[a]["kind"] != HEADING:
            raise Problem(f"{where}: the heading \"{run['opening']}\" is not above \"{run['text_opening']}\"")
    else:
        a = find(items, run["opening"], first + shift, notes, where)
    b = find(items, run["last_opening"], a + last - first, notes, where)
    if b < a:
        raise Problem(f"{where}: the run ends at {b}, before its start at {a}")
    return a, b


def passages(items, runs, titles, notes, where):
    """An entry's passages: its runs in order, a gap where pages of other places are skipped."""
    out, end, shift = [], None, 0
    numbers = list(items)
    for run in runs:
        a, b = find_run(items, run, shift, notes, where)
        shift = a - int(run["first"])
        between = end is None or any(end < n < a for n in numbers) or a < end
        if end is not None and between:
            out.append({"kind": GAP, "text": ""})
        for n in numbers:
            if a <= n <= b:
                i = items[n]
                out.append(dict(i, text=titles.get(i["text"], i["text"])) if i["kind"] == TABLE else i)
        end = b
    return out


def gray_png(jpeg):
    """A table's picture as 16 grays, black words on white, so the app can draw it in Night's colors. NOAA's colored
    rows, a bridge under construction, come out a light gray that the words stand on."""
    from PIL import Image, ImageChops
    r, g, b = Image.open(io.BytesIO(jpeg)).convert("RGB").split()
    top = ImageChops.lighter(ImageChops.lighter(r, g), b)
    low = ImageChops.darker(ImageChops.darker(r, g), b)
    gray = ImageChops.add(top, ImageChops.subtract(top, low)).point(lambda v: round(v / 17) * 17)
    out = io.BytesIO()
    gray.save(out, "PNG", optimize=True)
    return gray.width, gray.height, out.getvalue()


def write(path, chapters, dates, entries, rectangles, runs, titles, picture, notes):
    """The file at path; picture(book, name) gives a table's picture, or raises. Raises Problem with every fault found."""
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    faults = []
    try:
        db.executescript(SCHEMA)
        db.execute(f"PRAGMA user_version={FORM}")
        for number in sorted({c[0] for c in chapters}):
            of = {(e, y) for (b, _), (e, y, _) in chapters.items() if b == number}
            if len(of) != 1 or not all(next(iter(of))):
                faults.append(f"book {number}: its chapters give the editions {sorted(map(str, of))}")
                continue
            edition, year = next(iter(of))
            db.execute("INSERT INTO book VALUES (?,?,?,?)", (number, edition, year, max(d for (b, _), d in dates.items() if b == number)))
        regions = list(dict.fromkeys(e["region"] for e in entries))
        db.executemany("INSERT INTO region VALUES (?,?)", enumerate(regions, 1))
        pictures = {}
        for e in entries:
            key, where = e["entry"], e["name"]
            db.execute("INSERT INTO entry VALUES (?,?,?,?)", (int(key), regions.index(e["region"]) + 1, where, int(e["book"])))
            boxes = [tuple(float(r[c]) for c in ("south", "north", "west", "east")) for r in rectangles if r["entry"] == key]
            if not boxes or any(s >= n or w >= x for s, n, w, x in boxes):
                faults.append(f"{where}: no rectangle, or one turned about")
            db.executemany("INSERT INTO rectangle VALUES (?,?,?,?,?)", [(int(key), *b) for b in boxes])
            items = chapters[(int(e["book"]), int(e["chapter"]))][2]
            try:
                found = passages(items, [r for r in runs if r["entry"] == key], titles, notes, where)
            except Problem as p:
                faults.append(str(p))
                continue
            if not any(p["kind"] == PARAGRAPH for p in found):
                faults.append(f"{where}: no text")
            for n, p in enumerate(found, 1):
                number = None
                if p["kind"] == TABLE:
                    if p["file"] not in pictures:
                        try:
                            size = picture(int(e["book"]), p["file"])
                            pictures[p["file"]] = len(pictures) + 1
                            db.execute("INSERT INTO picture VALUES (?,?,?,?)", (pictures[p["file"]], *size))
                        except Exception as x:  # the table's name still shows, with the book to look in
                            notes.append(f"{where}: the picture of the table \"{p['text']}\" was not read: {x}")
                            pictures[p["file"]] = None
                    number = pictures[p["file"]]
                db.execute("INSERT INTO passage VALUES (?,?,?,?,?)", (int(key), n, p["kind"], p["text"], number))
        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    if faults:
        raise Problem("\n".join(faults))


def content(path):
    """What a file says, without the day NOAA stamped it: to tell whether anything changed."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != FORM:
            return None
        return [db.execute(q).fetchall() for q in (
            "SELECT number, edition, year FROM book ORDER BY 1", "SELECT * FROM region ORDER BY 1", "SELECT * FROM entry ORDER BY 1",
            "SELECT * FROM rectangle ORDER BY 1,2,3,4,5", "SELECT * FROM picture ORDER BY 1", "SELECT * FROM passage ORDER BY 1,2")]
    finally:
        db.close()


def lost(new, old):
    """What the file before had and this one does not: more than half an entry's words, or a table's picture."""
    def count(c):
        names = {e[0]: e[2] for e in c[2]}
        out = {}
        for entry, _, _, text, _ in c[5]:
            out[names[entry]] = out.get(names[entry], 0) + len(text.split())
        return out
    def pictured(c):
        names = {e[0]: e[2] for e in c[2]}
        return {(names[p[0]], p[3]): p[4] is not None for p in c[5] if p[2] == TABLE}
    now, then = count(new), count(old)
    words_gone = [f"{n}: {now[n]} words, and {then[n]} in the file before" for n in now if n in then and now[n] * 2 < then[n]]
    has, had = pictured(new), pictured(old)
    return words_gone + [f"{n}: the picture of the table \"{t}\" is gone" for (n, t), there in has.items() if not there and had.get((n, t))]


def previous_file(source, work):
    """The Coast Pilot's file of the set before, downloaded into work; None when that set has none."""
    row = build_set.previous_set(source)[1].get(build_set.PILOT)
    if row is None:
        return None
    path = os.path.join(work, "previous.db")
    build_set.fetch(f"{build_set.RELEASES}{row['release']}/{row['asset']}", path)
    if build_set.sha256(path) != row["sha256"]:
        raise Problem("the file of the set before is not the one its list names")
    return path


def fetch(url):
    """A file of NOAA's, and the day it was last changed."""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "StarshipCharts/1"}), timeout=120) as r:
                stamp = r.headers.get("Last-Modified")
                return r.read(), email.utils.parsedate_to_datetime(stamp).strftime("%Y-%m-%d") if stamp else None
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--previous", default="")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    target, trial = os.path.join(a.out, "coast-pilot.db"), os.path.join(a.work, "coast-pilot.db")
    notes, fault, code = [], None, 0
    try:
        entries, titles = read_tsv("entries.tsv"), {t["tag"]: t["title"] for t in read_tsv("tables.tsv")}
        wanted = sorted({(int(e["book"]), int(e["chapter"])) for e in entries})
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda c: fetch(f"{BASE}cp{c[0]}/CPB{c[0]}_C{c[1]:02d}_WEB.xml"), wanted))
        chapters = {c: read_chapter(xml) for c, (xml, _) in zip(wanted, got)}
        dates = {c: day for c, (_, day) in zip(wanted, got)}
        if not all(dates.values()):
            raise Problem("NOAA's server gave no date for a chapter")
        write(trial, chapters, dates, entries, read_tsv("rectangles.tsv"), read_tsv("runs.tsv"), titles,
              lambda book, name: gray_png(fetch(f"{BASE}cp{book}/images/{name}")[0]), notes)
        before = previous_file(a.previous, a.work)
        if before and (old := content(before)):
            new = content(trial)
            if gone := lost(new, old):
                raise Problem("\n".join(gone))
            code = 3 if new == old else 0
        if code == 0:
            os.replace(trial, target)
            with open(os.path.join(a.out, "date.txt"), "w", encoding="utf-8") as f:
                f.write(max(dates.values()))
    except Exception as x:
        fault, code = f"{x}" if isinstance(x, Problem) else f"{type(x).__name__}: {x}", 1
    with open(os.path.join(a.out, "problems.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(([fault] if fault else []) + notes))
    print({0: "the Coast Pilot's file is made", 3: "the Coast Pilot's text is the same", 1: "the Coast Pilot's file is not made"}[code])
    print(*([fault] if fault else []), *notes, sep="\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
