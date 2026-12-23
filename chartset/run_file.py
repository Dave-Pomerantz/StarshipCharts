"""Writes status/last-run.tsv, the date the weekly job last finished.

The job writes it every week, also in a week when NOAA changed nothing and no set is published, so that a device
can tell a quiet week from a job that has stopped. One name and one value a line, separated by a tab:

  run_utc        when the job finished
  newest_set     the newest published set, this run's or an earlier one
  changed        yes when this run published a set, no when nothing had changed
  zones_edition  the date of the National Weather Service's coastal marine zones in force, year-month-day

A Weather Service page that does not answer, or that changed its layout, keeps the zones' earlier date and does not
fail the job; a set that was built and published stands.

  python run_file.py --file status/last-run.tsv --changed yes|no --set TAG
"""
import argparse
import datetime as dt
import os
import re
import sys

ZONES_PAGE = "https://www.weather.gov/gis/MarineZones"
NAMES = ["run_utc", "newest_set", "changed", "zones_edition"]
# The Weather Service's file names: mz, the day, two letters of the month, two digits of the year.
MONTHS = {"ja": 1, "fe": 2, "mr": 3, "ap": 4, "my": 5, "jn": 6, "jl": 7, "au": 8, "se": 9, "oc": 10, "no": 11, "de": 12}


def zones_edition(page, today):
    """The newest coastal edition in force on `today`; one the page announces for a later day is left out."""
    dates = []
    for day, month, year in re.findall(r"\bmz(\d\d)([a-z]{2})(\d\d)\.zip", page.lower()):
        if month not in MONTHS:
            continue
        try:
            d = dt.date(2000 + int(year), MONTHS[month], int(day))
        except ValueError:
            continue
        if d <= today:
            dates.append(d)
    return max(dates).isoformat() if dates else None


def read(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return dict(line.rstrip("\n").split("\t", 1) for line in f if "\t" in line)


def write(path, values):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".partial"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for name in NAMES:
            f.write(f"{name}\t{values.get(name) or ''}\n")
    os.replace(tmp, path)


def update(path, now, changed, newest_set, fetch_page):
    old = read(path)
    zones = None
    try:
        zones = zones_edition(fetch_page(), now.date())
        if zones is None:
            print("::warning::the Weather Service's page names no marine zones file; the earlier date is kept", flush=True)
    except Exception as e:  # the zones' date is an extra; the run's own date is still written
        print(f"::warning::the marine zones page was not read, the earlier date is kept: {e}", flush=True)
    write(path, {"run_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "newest_set": newest_set or old.get("newest_set"),
                 "changed": changed, "zones_edition": zones or old.get("zones_edition")})


def main():
    import build_set

    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--changed", required=True, choices=["yes", "no"])
    ap.add_argument("--set", default="", help="the set this run published; empty keeps the earlier one")
    a = ap.parse_args()
    update(a.file, dt.datetime.now(dt.timezone.utc), a.changed, a.set,
           lambda: build_set.fetch(ZONES_PAGE, tries=2).decode("utf-8", "replace"))
    with open(a.file, encoding="utf-8") as f:
        print(f.read(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
