"""The eelgrass file: the state's answer in several pages comes out whole; with the last round alone no older round is asked for; with all,
a bed of an older round is kept only where the last one did not look; a round newer than the one whose terms were read is a fault; an outline
thinned stays within its limit; an empty answer, no answer, a page missing, too few beds and a layer renamed each fail and write no
file; whatever happens to it, the charts' set is made with the file of the set before, and the Coast Pilot's row stays; and turned
off, the set lists none. The workflow leaves it off unless the repository's variable says otherwise."""
import contextlib
import io
import json
import math
import os
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chartset"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_grass as g  # noqa: E402
import build_set as s  # noqa: E402
import publish_apart as u  # noqa: E402
import test_pilot as t  # noqa: E402

NAMES = ["Phase 1:  1995", "Phase 3:  2006/07", "Phase 6:  2019-2023", "Phase 6:  Project Areas"]


def box(w, s_, side):
    return [[w, s_], [w, s_ + side], [w + side, s_ + side], [w + side, s_], [w, s_]]


def feature(number, *rings, **attributes):
    return {"attributes": {"OBJECTID": number, **attributes}, "geometry": {"rings": list(rings)}}


def state():
    """Areas in a row from 71 W, each 0.1 degree wide; 1,200 beds in the first; older beds inside, outside and across the edge."""
    areas = [feature(i, box(-71 + 0.1 * i, 41.5, 0.1), YEAR=2018 + i, STUDY_AREA=f"Water {i}") for i in range(1, 6)]
    beds = [feature(i, box(-70.899 + 0.002 * (i % 40), 41.501 + 0.002 * (i // 40), 0.001), YEAR=2020, HABITAT="EELGRASS") for i in range(1200)]
    beds[0]["geometry"]["rings"].append(box(-70.8988, 41.5012, 0.0004))
    old = [feature(1, box(-70.85, 41.55, 0.01), HABITAT="eelgrass"), feature(2, box(-70.95, 41.55, 0.01), HABITAT="rupia"),
           feature(3, box(-70.905, 41.55, 0.01), HABITAT="eelgrass"), feature(4, box(-70.95, 41.45, 0.01), HABITAT="Freshwater sp")]
    newer = [feature(1, box(-70.95, 41.57, 0.01), HABITAT="eelgrass", YEAR="2007")]
    return [old, newer, beds, areas]


def service(layers, names=NAMES, drop=None, asked=None):
    def fetch(url, path=None, tries=4):
        if asked is not None:
            asked.append(url)
        if drop and re.search(drop, url):
            return b'{"features": []}'
        found = re.search(r"FeatureServer/(\d+)/query", url)
        if not found:
            return json.dumps({"layers": [{"id": i, "name": n} for i, n in enumerate(names)]}).encode()
        held = layers[int(found.group(1))]
        if "returnCountOnly" in url:
            return json.dumps({"count": len(held)}).encode()
        start = int(re.search(r"resultOffset=(\d+)", url).group(1))
        return json.dumps({"features": held[start:start + g.PAGE]}).encode()
    return fetch


def make(d, name, fetch, previous="", older=False):
    out = os.path.join(d, name)
    with contextlib.redirect_stderr(io.StringIO()):
        return g.run(os.path.join(d, "work"), out, previous, fetch, older), out


def main():
    with tempfile.TemporaryDirectory() as d:
        asked = []
        code, out = make(d, "good", service(state(), asked=asked))
        path = os.path.join(out, g.FILE)
        assert code == 0 and open(os.path.join(out, "date.txt"), encoding="utf-8").read() == "2020-01-01\n"
        assert sum("FeatureServer/2/query" in a and "resultOffset" in a for a in asked) == 3
        db = sqlite3.connect(path)
        assert db.execute("SELECT count(*), min(year), max(year) FROM area").fetchone() == (5, 2019, 2023)
        assert db.execute("SELECT first_year, last_year, last_round, count(*) FROM bed GROUP BY 1, 2, 3 ORDER BY 1").fetchall() == [(2020, 2020, 1, 1200)]
        assert not any(re.search("FeatureServer/[01]/query", a) for a in asked)
        every = os.path.join(make(d, "all", service(state()), older=True)[1], g.FILE)
        with contextlib.closing(sqlite3.connect(every)) as whole:
            assert whole.execute("SELECT first_year, last_year, last_round, count(*) FROM bed GROUP BY 1, 2, 3 ORDER BY 1").fetchall() == [(1995, 1995, 0, 2), (2007, 2007, 0, 1), (2020, 2020, 1, 1200)]
        # The bed with a hole has two rings, each closed; every column holds one number.
        assert db.execute("SELECT max(n) FROM (SELECT count(*) n FROM bed_ring GROUP BY bed)").fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM bed_ring r WHERE (SELECT lon_e6 || ' ' || lat_e6 FROM bed_point WHERE ring = r.id ORDER BY ord LIMIT 1)"
                          " <> (SELECT lon_e6 || ' ' || lat_e6 FROM bed_point WHERE ring = r.id ORDER BY ord DESC LIMIT 1)").fetchone() == (0,)
        assert {x for r in db.execute("SELECT typeof(lon_e6), typeof(lat_e6), typeof(ord) FROM bed_point") for x in r} == {"integer"}
        db.close()
        # The same map gives the same file, byte for byte, so it is not uploaded again.
        assert s.sha256(path) == s.sha256(os.path.join(make(d, "same", service(state()))[1], g.FILE))

        # Thinning: a round outline keeps within its limit and loses most of its points.
        circle = [(-70.8 + 0.001 * math.cos(a / 500 * math.tau), 41.5 + 0.001 * math.sin(a / 500 * math.tau)) for a in range(500)]
        circle.append(circle[0])
        thinned = [(x / 1e6, y / 1e6) for x, y in g.thin(circle)]
        assert 8 < len(thinned) < 100 and thinned[0] == thinned[-1]
        across = math.cos(math.radians(41.5)) * 111320

        def off(p):
            best = 1e9
            for a, b in zip(thinned, thinned[1:]):
                ax, ay, bx, by, x, y = (v for q in (a, b, p) for v in ((q[0] + 70.8) * across, (q[1] - 41.5) * 111320))
                k = min(1, max(0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)))
                best = min(best, math.hypot(x - ax - k * (bx - ax), y - ay - k * (by - ay)))
            return best
        assert max(map(off, circle)) < g.THIN + 0.15

        # Each fault writes no file and says why.
        def none(*_, **__):
            raise RuntimeError("no answer")
        few, bare = state(), state()
        few[2], bare[3] = few[2][:10], []
        far = state()
        far[2][5]["geometry"]["rings"][0][1] = [0, 0]
        twice = state()
        twice[2][700] = twice[2][3]
        for i, (fetch, words) in enumerate([(none, "no answer"), (service([[], [], [], []]), "0 areas"), (service(few), "only 10 beds"), (service(bare), "0 areas"),
                                            (service(state(), drop="FeatureServer/2/query.*resultOffset=500"), "gives 500"), (service(far), "outside Massachusetts"),
                                            (service(twice), "twice"), (service(state(), names=["Phase 1", "Phase 3", "Phase 7: new", "Phase 6: Project Areas"]), "years"),
                                            (service(state(), names=[*NAMES[:2], "Phase 7:  2024-2028", "Phase 7:  Project Areas"]), "terms of use"),
                                            (service(state(), names=["Beds"] * 4), "not there"), (lambda url, **_: b'{"error": {"code": 500}}', "fault")]):
            code, bad = make(d, f"bad{i}", fetch)
            said = open(os.path.join(bad, "problems.txt"), encoding="utf-8").read()
            assert code == 1 and not os.path.exists(os.path.join(bad, g.FILE)) and words in said, (i, said)

        # In the set: beside the Coast Pilot's, each kept when the other fails.
        pilot = os.path.join(d, "pilot")
        os.makedirs(pilot)
        t.small(os.path.join(pilot, "coast-pilot.db"))
        with open(os.path.join(pilot, "date.txt"), "w", encoding="utf-8") as f:
            f.write("2026-12-21\n")

        def both(tag, folder, spoilt=()):
            for key in (s.PILOT, s.GRASS):
                try:
                    u.publish(tag, folder, t.release((lambda b: b[:-9]) if key in spoilt else None), key)
                except ValueError:
                    assert key in spoilt

        def make_set(name, grass, previous="", spoilt=()):
            was = sys.argv
            real, s.main = s.main, lambda: (sys.argv.extend(["--grass", grass]), real())[1]
            try:
                return t.make_set(d, name, pilot, previous, publishing=lambda tag, folder: both(tag, folder, spoilt))
            finally:
                s.main, sys.argv = real, was
        code, rows, _ = make_set("set-both", out)
        assert code == 0 and list(rows) == [("chart", "US5X"), s.GRASS, s.PILOT], list(rows)
        row = rows[s.GRASS]
        assert row["version"] == "2020-01-01" and row["asset"] == g.FILE and s.row_fault(row) is None and float(row["west"]) == -70.9 and float(row["south"]) == 41.5
        before = os.path.join(d, "set-both", "set.tsv")
        assert make_set("set-same", out, before)[0] == 3 and make_set("set-nofile", os.path.join(d, "nothing"), before)[0] == 3
        assert make(d, "again", service(state()), before)[0] == 3
        # Turned off: the next set lists none, the charts and the Coast Pilot stay, and a set that never had one does not change.
        code, rows, _ = make_set("set-off", s.OFF, before)
        assert code == 0 and list(rows) == [("chart", "US5X"), s.PILOT], list(rows)
        assert make_set("set-off-again", s.OFF, os.path.join(d, "set-off", "set.tsv"))[0] == 3
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".github", "workflows", "chart-set.yml"), encoding="utf-8") as f:
            assert "EELGRASS: ${{ vars.EELGRASS || 'off' }}" in f.read()
        for spoilt in ((s.GRASS,), (s.PILOT,), (s.GRASS, s.PILOT)):
            code, rows, _ = make_set("set-" + "-".join(k[0] for k in spoilt), out, spoilt=spoilt)
            assert code == 0 and list(rows) == [("chart", "US5X")] + [k for k in (s.GRASS, s.PILOT) if k not in spoilt], list(rows)
        # A bed with no outline would not open in the app.
        broken = os.path.join(d, "broken.db")
        with open(path, "rb") as a, open(broken, "wb") as b:
            b.write(a.read())
        db = sqlite3.connect(broken)
        db.execute("DELETE FROM bed_point WHERE ring = 7")
        db.commit()
        db.close()
        t.fails(lambda: u.check(s.GRASS, broken, {"bytes": str(os.path.getsize(broken)), "sha256": s.sha256(broken)}), "no outline")
    print("ok")


if __name__ == "__main__":
    main()
