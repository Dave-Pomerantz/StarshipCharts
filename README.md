# StarshipCharts

Weekly sets of NOAA's electronic charts and gridded depths for Penobscot Bay to Narragansett Bay, for the Starship app's own devices.

Each set is a release. Its `set.tsv` lists every file of the set: the kind (chart, grid, pilot or grass), NOAA's name and version, the release that holds the file, its size and SHA-256. A file unchanged since an earlier set stays in the earlier release, so every set can be read again later without copying unchanged files.

- **Charts** are NOAA's own zips, unaltered, as published at charts.noaa.gov, with NOAA's user agreement inside. A chart enters a set when NOAA's catalogue lists it as active and its bounds meet the region in `chartset/region.tsv`; it changes when NOAA's edition or update number changes, and a cancelled chart leaves the next set.
- **Grids** are converted from NOAA's S-102 Bathymetric Surface files (bucket `noaa-s102-pds`, edition 3.0.0). The conversion keeps every cell's depth, NOAA's stated uncertainty and the survey behind it, and adds coarser levels that keep each block's shallowest depth. The layout is described at the top of `chartset/grid_file.py`.

- **The Coast Pilot** is one file, `coast-pilot.db`: the text of 9 chapters of NOAA's Coast Pilot 1 and 2, in NOAA's words, joined to a list of 215 places from Portland to Block Island with the rectangles they cover. The list is in `chartset/pilot/` and the file's layout at the top of `chartset/build_pilot.py`. It is made apart from the charts. When NOAA's text no longer matches the list, the set keeps the file before and the job opens an issue that names the place.
- **The eelgrass map** is one file, `eelgrass.db`, and is **turned off unless the repository's variable `EELGRASS` is set** (Settings, Secrets and variables, Actions, Variables). `last` puts in the beds that the Massachusetts Department of Environmental Protection (MassDEP), Wetlands Program, mapped in its last round, 2019 to 2023, each with its survey's year, and the areas that round looked at. `all` adds the older rounds' beds that lie at least partly outside those areas. `off`, or the variable deleted, leaves the file out of the next set; a device that already has one keeps it. A change takes effect with the next set. The outlines are thinned by at most 0.6 m. The source is the state's own service, named in `chartset/build_grass.py`, where the file's layout and the state's terms are too. It is made apart from the charts. When the service does not answer, or gives far fewer beds than it had, the set keeps the file before and the job opens an issue.

The grids are not NOAA's product and are not for navigation. NOAA publishes S-102 as a test product, to be used with the official charts, and the converted files are derived from it by this repository's code. NOAA's charts and grids are works of the United States government.

`.github/workflows/chart-set.yml` builds a set each Friday and on request.

`status/last-run.tsv` holds the date the job last finished, saved each week also when NOAA changed nothing, with the newest set and the date of the National Weather Service's marine zones in force.

Where a set holds it, the eelgrass map is © Massachusetts Department of Environmental Protection (MassDEP), Wetlands Program. The state gives the data "as is", made for planning, with no warranty of its accuracy, currency or suitability for any purpose. The state has not reviewed or endorsed the converted file.
