# EV Charger Siting: London

Where should London add its next public EV chargers? This project measures walking access from homes
without off-street parking to public chargers, ranks the gaps, and picks new sites that cover the most
unmet demand. Built on PostGIS and pgRouting, with a QGIS plugin and a static web map.

Status: data ingest.

## Setup (Windows)

1. PostgreSQL + PostGIS + pgRouting: EDB installer, then Stack Builder > Spatial Extensions >
   PostGIS bundle (includes pgRouting). Tested with PostgreSQL 18.1, PostGIS 3.6.1, pgRouting 4.0.0
   on port 5433 (set in config/settings.toml or PGPORT).
2. Python environment (Miniforge Prompt):

   ```
   conda env create -f environment.yml
   conda env config vars set PYTHONNOUSERSITE=1 -n evsite
   conda activate evsite
   pip install -e . --no-deps
   ```

3. Copy `.env.example` to `.env` and set `PGPASSWORD`.
4. Create the database:

   ```
   evsite db init
   ```

## Commands

| Command | Does |
| --- | --- |
| `evsite db init` | Create database `evsite`, extensions postgis and pgrouting, schemas |
| `evsite db info` | Show server and extension versions |
| `evsite ingest` | Download sources and load `raw` and `ref` tables (steps: boundaries, census, dft, osm, ocm) |
| `evsite ingest --only osm ocm` | Run selected steps; `--refresh` downloads again |
| `evsite network` | Build the walking graph (`net.edges`, `net.nodes`), label components, snap OA centroids |
| `evsite model` | Build `model.demand`, `model.chargers`, `model.candidates` (`--only demand supply candidates`) |
| `evsite access` | Walk times OA to chargers and candidates (`model.oa_reach`), today's access (`results.oa_access`), candidate coverage (`model.coverage`) |
| `evsite optimise` | Choose new sites (maximal covering, PuLP + CBC) and a greedy baseline; `--minutes 3`, `--sites 50` for other runs. Writes `results.run`, `results.sites`, `results.oa_gain`, view `results.sites_map` |
| `evsite curve` | Coverage at several site counts (default 100, 250, 500, 1000, 2000), optimiser vs greedy; `--sites 100 500`, `--minutes 3`. Writes `results.curve` |
| `evsite maps` | Map tables for the latest optimiser run at the headline limit (`--run-id N` for another): `results.map_oa`, `map_sites`, `map_chargers`, `map_borough` |
| `evsite export` | Website data in `data/web/`: ranked sites (greedy, 2,000 per limit; `--max-sites N`), `oa.pmtiles`, borough outlines, chargers, `summary.json`, atlas PDF copy if present. Uses the `access` and `optimise` results |
| `evsite config` | Print resolved settings |

## QGIS project and borough atlas

1. `evsite maps` builds the map tables.
2. In QGIS, add a PostgreSQL connection named `evsite` in the Browser (an authentication configuration keeps the password out of project files).
3. Open the Python Console, Show Editor, open `qgis/build_project.py` and run it.

It writes `qgis/london_ev_access.qgz` (passwords removed; QGIS asks for them on open) and `data/out/atlas_boroughs.pdf`, one A4 page per borough.

## Website

Static page in `web/`; data files in R2 under `evsite/` (URL set in `web/config.js`).

1. `evsite export`
2. `rclone copy data\web r2:eo-portfolio/evsite --header-upload "Cache-Control: public, max-age=86400" --progress` (rclone remote `r2`, in the `evsite` env)
3. R2 CORS: allow the site origin and `http://localhost:8000`; expose `ETag`, `Content-Length`, `Content-Range`.
4. Local check: `python -m http.server 8000` in `web/`, open http://localhost:8000. PMTiles needs HTTP range requests, which `http.server` lacks, so the local check reads data from R2.
5. Cloudflare Pages: direct upload of `web/` to project `londonevaccess`.

## Layout

```
config/settings.toml   walk speed, walk limit, number of sites, R2
sql/                   schema DDL and routing queries
src/evsite/            package
qgis_plugin/           QGIS Processing plugin (M6)
qgis/                  styled project and atlas layout (M6)
web/                   public map (M7)
tests/                 pytest; `pytest -m db` runs tests against a live database
```

## Data credits

Census 2021 (ONS, Nomis), DfT vehicle licensing statistics, ONS Open Geography boundaries,
OpenStreetMap contributors (ODbL), Open Charge Map. All contain public sector information licensed
under the Open Government Licence v3.0 where applicable.
