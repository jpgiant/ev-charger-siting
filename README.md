# EV Charger Siting: London

Where should London put its next public EV chargers? About 1.34 million car-owning households in
London live in flats or terraced houses and usually cannot charge at home. This project measures how
many of them can walk to a public charger within a few minutes, maps the gaps, and ranks new sites
by how many extra homes each one brings within reach.

**Live map:** https://londonevaccess.pages.dev

![Website: walk time to the nearest public charger and the first 100 new sites](docs/img/site-overview.png)

## Results

Headline walk limit 5 minutes (about 400 m on foot), 26,369 Output Areas, 33 boroughs.

| New sites | 3 min | 5 min | 10 min |
| ---: | ---: | ---: | ---: |
| today | 33.9% | **55.3%** | 81.6% |
| 100 | 36.5% | **59.8%** | 89.9% |
| 250 | | 64.9% | |
| 500 | 44.2% | 71.8% | 99.4% |
| 1,000 | 52.0% | 82.0% | 100% |
| 2,000 | 64.3% | 93.9% | 100% |

Share of no-driveway car households within the walk limit of a public AC charger.

```mermaid
xychart-beta
    title "Homes within reach as new sites are added"
    x-axis "New sites" [0, 100, 500, 1000, 2000]
    y-axis "Share of homes (%)" 0 --> 100
    line [33.9, 36.5, 44.2, 52.0, 64.3]
    line [55.3, 59.8, 71.8, 82.0, 93.9]
    line [81.6, 89.9, 99.4, 100, 100]
```

Lines from bottom to top: 3, 5 and 10 minutes.

- **Each extra site adds less.** At 5 minutes the first 100 sites bring about 60,000 more homes within reach. Later sites reach fewer homes each, because the densest gaps are filled first.
- **The gaps are in outer London.** Inner boroughs are close to full coverage today: Kensington and Chelsea is at 99.7% with 583 AC sites and gets no new sites. Barking and Dagenham starts at 15.3% and reaches 31.6% with 9 of the first 100 sites.
- **Greedy ranking is near optimal.** An exact maximal covering model (integer program) beats the greedy ranking by at most 0.9 percentage points at every site count tested. The website uses the greedy order, because the first N of a greedy list are always the best N it found, so one list serves every slider position.
- **The walk limit matters as much as the budget.** Moving from 5 to 10 minutes lifts coverage today from 55% to 82%, about what 1,000 new sites achieve at 5 minutes.

Selecting a borough in the table zooms to it and fades the rest of London:

![Borough highlighted on the website](docs/img/site-borough.png)

Phone layout, with the controls pinned below the map:

<img src="docs/img/site-mobile.png" alt="Phone layout" width="320">

## How it works

```mermaid
flowchart LR
    subgraph Sources
        ONS[ONS boundaries<br/>OA, LSOA, borough,<br/>OA centroids]
        CEN[Census 2021<br/>TS044, TS045]
        DFT[DfT VEH0145<br/>plug-in vehicles]
        OSM[OpenStreetMap<br/>Geofabrik extract]
        OCM[Open Charge Map API]
    end
    subgraph PostGIS["PostgreSQL + PostGIS + pgRouting"]
        RAW[(raw, ref)]
        NET[(net: walking graph<br/>973k edges)]
        MOD[(model: demand,<br/>chargers, candidates)]
        RES[(results: access,<br/>runs, sites, curve)]
    end
    subgraph Outputs
        QGIS[QGIS project +<br/>borough atlas PDF]
        WEB[data/web:<br/>PMTiles + JSON]
        R2[Cloudflare R2]
        SITE[MapLibre site on<br/>Cloudflare Pages]
    end
    ONS & CEN & DFT & OSM & OCM -->|evsite ingest| RAW
    RAW -->|evsite network| NET
    RAW -->|evsite model| MOD
    NET & MOD -->|evsite access<br/>pgr_drivingDistance| RES
    RES -->|evsite optimise / curve<br/>PuLP + CBC, greedy| RES
    RES -->|evsite maps| QGIS
    RES -->|evsite export| WEB
    QGIS --> WEB
    WEB -->|rclone| R2
    R2 --> SITE
```

1. **Demand.** For each 2021 Output Area: car-owning households × share of households in flats or terraced houses (Census TS045 and TS044). Flats and terraces stand in for "no off-street parking". DfT plug-in vehicle counts are kept as a check column, not as demand, because they measure today's EV owners rather than the households that will need public charging.
2. **Existing chargers.** Open Charge Map sites plus OpenStreetMap stations not already in OCM, merged within 25 m. Non-operational, planned and private sites are dropped. Access is measured to AC chargers (up to 22 kW), the kind used for long-stay charging near home. Rapid chargers are mapped but not counted.
3. **Walking network.** OSM ways usable on foot, split at junctions, in British National Grid metres. 97.8% of edges are in the main connected component. Output Area population-weighted centroids and sites are snapped to the nearest node, and the snap distance is added to the walk.
4. **Walk times.** `pgr_drivingDistance` from every OA centroid up to 10 minutes at 4.8 km/h, in batches of 500 start nodes. This gives the walk time to the nearest existing charger, and the set of OAs each candidate would bring within each limit.
5. **Candidates.** About 76,000 possible sites: one residential street point per 100 m grid cell, car parks (at least 500 m² or 20 spaces), supermarkets and libraries. Candidates within 25 m of an existing AC charger are dropped.
6. **Site choice.** Maximal covering location problem: pick p sites to maximise the demand newly within the limit. Solved exactly with PuLP and CBC (0.1% gap), and as a greedy ranking. Candidates with identical coverage sets are merged first, which roughly halves the list.
7. **Delivery.** `evsite export` writes the greedy order of 2,000 sites per limit, Output Area tiles (PMTiles) and compact JSON. The browser recolours areas with MapLibre feature state as the slider moves, so no server is needed.

### Limitations

- Charger data is crowd-sourced. OCM and OSM miss some sites and keep some removed ones.
- Flats and terraces are a proxy for "no driveway". Some terraces have parking, and some semi-detached houses don't.
- A home counts as served if any charger is within the limit. Socket numbers and queuing are ignored (a capacity-aware two-step floating catchment is a possible extension).
- Electricity network headroom, kerb space and land ownership are not modelled.

## QGIS project and borough atlas

`qgis/build_project.py` builds a styled QGIS project on the PostGIS results, with an atlas layout giving one A4 page per borough: a map of walk times and new sites, a site table and credits. It is exported as a 33-page PDF and as single-page files used by the website.

![QGIS project built from PostGIS](docs/img/qgis-project.png)

![Atlas page for Redbridge](docs/img/atlas-page.png)

## Stack

| Area | Tools |
| --- | --- |
| Database | PostgreSQL 18, PostGIS 3.6, pgRouting 4.0 |
| Pipeline | Python 3.12, GeoPandas, Shapely 2, pyogrio (GDAL), psycopg 3, SQLAlchemy, Pydantic settings, `evsite` CLI |
| Optimisation | PuLP with CBC (exact), greedy maximal covering |
| Desktop GIS | QGIS (PyQGIS project and atlas build) |
| Web | MapLibre GL JS 4.7, PMTiles 3.2, OpenFreeMap basemap, plain HTML, CSS and JavaScript |
| Hosting | Cloudflare R2 (data, PMTiles, PDFs), Cloudflare Pages (site), rclone |
| Quality | pytest (unit and database tests), ruff |

## Setup (Windows)

1. PostgreSQL + PostGIS + pgRouting: EDB installer, then Stack Builder > Spatial Extensions >
   PostGIS bundle (includes pgRouting). Tested with PostgreSQL 18.1, PostGIS 3.6.1, pgRouting 4.0.0
   on port 5433 (set in `config/settings.toml` or `PGPORT`).
2. Python environment (Miniforge Prompt):

   ```
   conda env create -f environment.yml
   conda env config vars set PYTHONNOUSERSITE=1 -n evsite
   conda activate evsite
   pip install -e . --no-deps
   ```

3. Copy `.env.example` to `.env` and set `PGPASSWORD` (and `OCM_API_KEY`).
4. Create the database: `evsite db init`

Full run: `evsite ingest`, `evsite network`, `evsite model`, `evsite access`, `evsite optimise`,
`evsite curve`, `evsite maps`, `evsite export`.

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
| `evsite export` | Website data in `data/web/`: ranked sites (greedy, 2,000 per limit; `--max-sites N`), `oa.pmtiles`, `oas.json`, borough outlines, chargers, `summary.json`, atlas and borough PDFs if present |
| `evsite config` | Print resolved settings |

Settings (walk speed, limits, candidate rules, solver, R2) are in `config/settings.toml`.

## Building the QGIS project

1. `evsite maps`
2. In QGIS, add a PostgreSQL connection named `evsite` in the Browser (an authentication configuration keeps the password out of project files).
3. Python Console > Show Editor, open `qgis/build_project.py` and run it.

Writes `qgis/london_ev_access.qgz` (passwords removed; QGIS asks for them on open),
`data/out/atlas_boroughs.pdf` and `data/out/boroughs/borough_<code>.pdf`.

## Publishing the website

Static page in `web/`; data in R2 under `evsite/` (URL in `web/config.js`).

1. `evsite export`
2. `rclone copy data\web r2:eo-portfolio/evsite --header-upload "Cache-Control: public, max-age=3600" --progress`
3. R2 CORS: allow the site origin and `http://localhost:8000`; expose `ETag`, `Content-Length`, `Content-Range`.
4. Local check: `python -m http.server 8000` in `web/`, open http://localhost:8000. PMTiles needs HTTP range requests, which `http.server` lacks, so the local check reads data from R2.
5. Cloudflare Pages: direct upload of `web/` to project `londonevaccess`.

## Layout

```
config/settings.toml   walk speed, walk limits, candidate rules, solver, R2
sql/                   schema, demand, supply, candidates, access, results and map tables
src/evsite/            package and CLI
qgis/                  PyQGIS project and atlas build
web/                   public map (HTML, CSS, JS)
docs/img/              screenshots
tests/                 pytest; `pytest -m db` runs tests against a live database
```

## Data credits

Contains OS data © Crown copyright and database right. ONS Open Geography boundaries and Census 2021
(Nomis), DfT vehicle licensing statistics: Open Government Licence v3.0. © OpenStreetMap contributors
(ODbL). Open Charge Map (CC BY 4.0). Basemap © OpenFreeMap, OpenMapTiles.
