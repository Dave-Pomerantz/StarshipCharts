"""The weekly run file: a quiet week moves the run's date and keeps the set, a page that does not answer keeps the
zones' earlier date, and an edition announced for a later day is not yet in force."""
import datetime as dt
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chartset"))
import run_file as r  # noqa: E402

PAGE = ('<a href="/source/gis/Shapefiles/WSOM/mz18mr25.zip">mz18mr25.zip</a> <a href="/x/mz16ap26.zip">mz16ap26.zip</a>'
        '<a href="/x/mz02mr27.zip">mz02mr27.zip</a> <a href="/x/oz01de26.zip">oz01de26.zip</a> mz99ap26.zip mzddmmyy')


def no_answer():
    raise RuntimeError("no answer")


def main():
    assert r.zones_edition(PAGE, dt.date(2026, 12, 23)) == "2026-04-16"
    assert r.zones_edition(PAGE, dt.date(2027, 3, 2)) == "2027-03-02"
    assert r.zones_edition("<html>moved</html>", dt.date(2026, 12, 23)) is None
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "status", "last-run.tsv")
        week = dt.datetime(2026, 12, 25, 9, 36, 0, tzinfo=dt.timezone.utc)
        r.update(path, week, "yes", "set-20261225-0935", lambda: PAGE)
        assert r.read(path) == {"run_utc": "2026-12-25T09:36:00Z", "newest_set": "set-20261225-0935", "changed": "yes",
                                "zones_edition": "2026-04-16"}
        for page in (no_answer, lambda: "<html>moved</html>"):
            week += dt.timedelta(days=7)
            r.update(path, week, "no", "", page)
            assert r.read(path) == {"run_utc": week.strftime("%Y-%m-%dT%H:%M:%SZ"), "newest_set": "set-20261225-0935",
                                    "changed": "no", "zones_edition": "2026-04-16"}
        assert os.listdir(os.path.dirname(path)) == ["last-run.tsv"]
    print("weekly run file: ok")


if __name__ == "__main__":
    main()
