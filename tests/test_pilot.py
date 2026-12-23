"""The Coast Pilot's file: the runs of four harbors come out as the list says; the same words with other numbers still match; a
missing opening line fails and writes no file; an entry's lost words fail; a table's lost picture costs that
table alone; and whatever happens to it, the charts' set is made, with the file of the set before."""
import contextlib
import io
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chartset"))
import build_pilot as p  # noqa: E402
import build_set as s  # noqa: E402

ENTRIES, RUNS = p.read_tsv("entries.tsv"), p.read_tsv("runs.tsv")
RECTANGLES = p.read_tsv("rectangles.tsv")
HARBORS = ("Hadley Harbor", "Scituate Harbor", "Great Salt Pond (New Harbor), Block Island", "Nantucket Harbor")


def book(shift=0, without=None):
    """Chapters with every opening of the list at its number, and other words between, so no text of NOAA's is kept here."""
    chapters = {}
    for run in RUNS:
        e = next(e for e in ENTRIES if e["entry"] == run["entry"])
        items = chapters.setdefault((int(e["book"]), int(e["chapter"])), {})
        first, last = int(run["first"]), int(run["last"])
        for n in range(first, last + 1):
            items.setdefault(n + shift, {"kind": p.PARAGRAPH, "text": f"Filler {n} of the book, which opens no run at all here."})
        if run["text_opening"]:
            for k in range(int(run["headings"])):
                items[first + k + shift] = {"kind": p.HEADING, "text": run["opening"] if k == 0 else f"Heading {k}"}
            items[int(run["text_first"]) + shift] = {"kind": p.PARAGRAPH, "text": run["text_opening"]}
        else:
            items[first + shift] = {"kind": p.PARAGRAPH, "text": run["opening"]}
        items[last + shift] = {"kind": items[last + shift]["kind"] if last == first else p.PARAGRAPH, "text": run["last_opening"]}
    if without:
        for items in chapters.values():
            for n in [n for n, i in items.items() if i["text"].startswith(without)]:
                del items[n]
    return {c: ("56th", "2027", dict(sorted(i.items()))) for c, i in chapters.items()}


def numbers(chapters, name):
    e = next(e for e in ENTRIES if e["name"] == name)
    items = chapters[(int(e["book"]), int(e["chapter"]))][2]
    return [p.find_run(items, r, 0, [], name) for r in RUNS if r["entry"] == e["entry"]]


def fails(act, words):
    try:
        act()
    except p.Problem as x:
        assert words in str(x), x
        return
    raise AssertionError("no fault was found")


def small(path, text="one two three four", picture=b"png", reader=None):
    """A file of one entry, in the app's form."""
    chapter = {1: {"kind": p.PARAGRAPH, "text": text}, 2: {"kind": p.TABLE, "text": "Bridges", "file": "b.jpg"}}
    entry = {"entry": "1", "region": "R", "name": "E", "book": "2", "chapter": "4"}
    run = {"entry": "1", "first": "1", "last": "2", "opening": p.opening(chapter[1]), "text_opening": "", "last_opening": "Bridges"}

    def get(*_):
        if reader:
            return reader()
        if picture is None:
            raise RuntimeError("no answer")
        return 8, 4, picture
    notes = []
    p.write(path, {(2, 4): ("56th", "2027", chapter)}, {(2, 4): "2026-12-21"}, [entry],
            [{"entry": "1", "south": "41", "north": "42", "west": "-71", "east": "-70"}], [run], {}, get, notes)
    return notes


CATALOGUE = ("<x><Header><dt_valid>d</dt_valid></Header><cell><name>US5X</name><status>Active</status><edtn>1</edtn><updn>0</updn>"
             "<zipfile_location>chart</zipfile_location><vertex><lat>41.5</lat><long>-70.5</long></vertex></cell></x>").encode()


def make_set(d, name, pilot, previous=""):
    """build_set.py's main with one chart and no network: its exit code and the rows it wrote."""
    out = os.path.join(d, name)

    def fetch(url, path=None, tries=4):
        body = {s.CHARTS_CATALOGUE: CATALOGUE, s.GRIDS_CATALOGUE: b"<x/>", "chart": b"zip"}[url]
        if path is None:
            return body
        with open(path, "wb") as f:
            f.write(body)
        return path
    was, s.fetch, args = s.fetch, fetch, sys.argv
    sys.argv = ["build_set.py", "--work", os.path.join(d, "w"), "--out", out, "--tag", name, "--pilot", pilot, "--previous", previous]
    try:
        code = s.main()
    finally:
        s.fetch, sys.argv = was, args
    path = os.path.join(out, "set.tsv")
    if not os.path.exists(path):
        return code, {}, ""
    uploads = os.path.join(out, f"upload-{name}.txt")
    with open(path, encoding="utf-8") as f:
        rows = s.read_set(f.read())[1]
    if not os.path.exists(uploads):
        return code, rows, ""
    with open(uploads, encoding="utf-8") as u:
        return code, rows, u.read()


def main():
    as_listed = book()
    for name in HARBORS:
        key = next(e["entry"] for e in ENTRIES if e["name"] == name)
        listed = [(int(r["first"]), int(r["last"])) for r in RUNS if r["entry"] == key]
        assert numbers(as_listed, name) == listed, name
        # An edition that numbers its paragraphs anew.
        assert numbers(book(shift=7), name) == [(a + 7, b + 7) for a, b in listed], name
    key = next(e["entry"] for e in ENTRIES if e["name"] == "Hadley Harbor")
    first = next(r for r in RUNS if r["entry"] == key)
    start = first["text_opening"] or first["opening"]
    with tempfile.TemporaryDirectory() as d:
        whole = os.path.join(d, "whole.db")
        dates = {c: "2026-12-21" for c in as_listed}
        p.write(whole, as_listed, dates, ENTRIES, RECTANGLES, RUNS, {}, lambda *_: (1, 1, b"x"), [])
        db = sqlite3.connect(whole)
        assert db.execute("SELECT count(*) FROM entry").fetchone()[0] == len(ENTRIES) == 215
        db.close()
        fails(lambda: p.write(whole, book(without=start), dates, ENTRIES, RECTANGLES, RUNS, {}, lambda *_: (1, 1, b"x"), []), "Hadley Harbor")

        # What the file before had and this one has not.
        a, b = os.path.join(d, "a.db"), os.path.join(d, "b.db")
        assert small(a) == []
        small(b)
        assert p.content(a) == p.content(b) and p.lost(p.content(b), p.content(a)) == []
        small(b, text="one")
        assert "words" in p.lost(p.content(b), p.content(a))[0]
        assert "was not read" in small(b, picture=None)[0]
        assert p.lost(p.content(b), p.content(a)) == []
        # A picture that is whole reads; one cut short, or a page in its place, is that table's fault alone.
        from PIL import Image
        jpeg = io.BytesIO()
        Image.effect_noise((200, 100), 60).convert("RGB").save(jpeg, "JPEG")
        jpeg = jpeg.getvalue()
        assert p.gray_png(jpeg)[:2] == (200, 100)
        for bad in (jpeg[:len(jpeg) // 2], b"<html>gone</html>", b""):
            assert "was not read" in small(b, reader=lambda: p.gray_png(bad))[0]
            c = p.content(b)
            assert c[4] == [] and [(r[2], r[4]) for r in c[5]] == [(p.PARAGRAPH, None), (p.TABLE, None)]

        # The charts' set, with a new file, the same file, none, and files that do not read.
        folder = os.path.join(d, "pilot")
        os.makedirs(folder)
        code, rows, upload = make_set(d, "set-0", folder)
        assert code == 0 and list(rows) == [("chart", "US5X")]
        without = os.path.join(d, "set-0", "set.tsv")
        assert make_set(d, "set-none", folder, without)[0] == 3
        small(os.path.join(folder, "coast-pilot.db"))
        with open(os.path.join(folder, "date.txt"), "w", encoding="utf-8") as f:
            f.write("2026-12-21")
        code, rows, upload = make_set(d, "set-1", folder, without)
        row = rows[s.PILOT]
        assert code == 0 and upload == "coast-pilot.db\n" and rows[("chart", "US5X")]["release"] == "set-0"
        assert (row["version"], row["release"], row["west"], row["north"]) == ("2026-12-21", "set-1", "-71.000000", "42.000000")
        assert row["sha256"] == s.sha256(os.path.join(d, "set-1", "assets", "coast-pilot.db"))
        before = os.path.join(d, "set-1", "set.tsv")
        assert make_set(d, "set-same", folder, before)[0] == 3
        for bad in ("no file", "not a database", "no date"):
            path = os.path.join(folder, "coast-pilot.db")
            if bad == "no file":
                os.remove(path)
            elif bad == "not a database":
                with open(path, "wb") as f:
                    f.write(b"x" * 5000)
            else:
                small(path, text="one two three four five")
                os.remove(os.path.join(folder, "date.txt"))
            assert make_set(d, "set-" + bad.replace(" ", ""), folder, before)[0] == 3, bad
            assert s.pilot_row(folder, None, "t", d) is None, bad
            code, rows, _ = make_set(d, "again-" + bad.replace(" ", ""), folder)
            assert code == 0 and list(rows) == [("chart", "US5X")], bad
        # A set made for a chart's new version carries the Coast Pilot's row along.
        old = open(before, encoding="utf-8").read().replace("\t1.0\t", "\t0.9\t")
        with open(before, "w", encoding="utf-8", newline="\n") as f:
            f.write(old)
        code, rows, upload = make_set(d, "set-2", folder, before)
        assert code == 0 and rows[s.PILOT] == row and upload == ""

        # The file before is the one its list names, by address and by checksum.
        was = s.fetch
        asked = []

        def fetch(url, path=None, tries=4):
            asked.append(url)
            with open(path, "wb") as f, open(os.path.join(d, "set-1", "assets", "coast-pilot.db"), "rb") as g:
                f.write(g.read() if len(asked) == 1 else b"other")
        s.fetch = fetch
        try:
            assert p.content(p.previous_file(before, d))
            assert asked == ["https://github.com/Dave-Pomerantz/StarshipCharts/releases/download/set-1/coast-pilot.db"]
            fails(lambda: p.previous_file(before, d), "not the one")
            assert p.previous_file(without, d) is None
        finally:
            s.fetch = was
    print("ok")


if __name__ == "__main__":
    with contextlib.redirect_stdout(io.StringIO()) as quiet:
        try:
            main()
        except BaseException:
            sys.stderr.write(quiet.getvalue())
            raise
    print("ok")
