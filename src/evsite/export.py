"""Static files for the web map: OA tiles, ranked sites, chargers and summary JSON."""

from __future__ import annotations

import json
import shutil
from datetime import date

import geopandas as gpd
import pandas as pd
from sqlalchemy import text

from evsite import db, optimise
from evsite.config import DATA_DIR, Settings

OUT = DATA_DIR / "web"
ATLAS = DATA_DIR / "out" / "atlas_boroughs.pdf"
BOROUGH_PDFS = DATA_DIR / "out" / "boroughs"
MAX_SITES = 2000

# simplified OA polygons with today's walk time; 3 m tolerance keeps shared edges tidy
OAS = """
SELECT o.oa21cd, o.lad_code AS borough,
       round(a.demand::numeric, 1)::float8 AS demand,
       ceil(a.nearest_s / 6) / 10 AS walk_min,  -- rounded up: 5.0 means within 300 s
       ST_Transform(ST_SimplifyPreserveTopology(o.geom, 3), 4326) AS geom
FROM ref.oa o
JOIN results.oa_access a USING (oa21cd)
ORDER BY o.oa21cd
"""

BOROUGHS = """
SELECT code, name,
       ST_XMin(e) AS x0, ST_YMin(e) AS y0, ST_XMax(e) AS x1, ST_YMax(e) AS y1
FROM (SELECT code, name, ST_Extent(ST_Transform(geom, 4326)) AS e FROM ref.borough
      GROUP BY code, name) b
ORDER BY name
"""

# candidate locations with the nearest named street and borough
SITES = """
SELECT c.id, c.kind, coalesce(c.name, st.name) AS name, b.code AS borough,
       ST_X(ST_Transform(c.geom, 4326)) AS lon, ST_Y(ST_Transform(c.geom, 4326)) AS lat
FROM model.candidates c
LEFT JOIN LATERAL (
    SELECT e.name FROM net.edges e WHERE e.name IS NOT NULL ORDER BY e.geom <-> c.geom LIMIT 1
) st ON true
LEFT JOIN LATERAL (
    SELECT code FROM ref.borough b WHERE ST_Intersects(b.geom, c.geom) LIMIT 1
) b ON true
WHERE c.id = ANY(:ids)
"""

# borough outlines for the map and zoom-to
BOROUGH_SHAPES = """
SELECT code, name, ST_Transform(ST_SimplifyPreserveTopology(geom, 15), 4326) AS geom
FROM ref.borough
"""

CHARGERS = """
SELECT kind, ST_X(ST_Transform(geom, 4326)) AS lon, ST_Y(ST_Transform(geom, 4326)) AS lat
FROM model.chargers
WHERE in_london
ORDER BY id
"""

# headline optimiser result, for the footnote
OPTIMISED = """
SELECT params FROM results.run
WHERE params ->> 'method' = 'optimiser' AND (params ->> 'minutes')::int = :m
  AND (params ->> 'n_sites')::int = :p
ORDER BY run_id DESC LIMIT 1
"""


def first_rank(order: list[int], cover: dict[int, set[str]]) -> dict[str, int]:
    """Rank (1-based) of the first site in order that reaches each OA."""
    out: dict[str, int] = {}
    for i, c in enumerate(order, 1):
        for oa in cover[c]:
            out.setdefault(oa, i)
    return out


def gains(order: list[int], cover: dict[int, set[str]], demand: dict[str, float]) -> list[float]:
    """Demand each site adds, in pick order."""
    covered: set[str] = set()
    out = []
    for c in order:
        new = cover[c] - covered
        out.append(sum(demand[a] for a in new))
        covered |= new
    return out


def write_json(name: str, obj) -> int:
    path = OUT / name
    path.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    return path.stat().st_size


def run(st: Settings, max_sites: int = MAX_SITES) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    eng = db.engine(st.db)
    limits = sorted(st.access.limits)
    sizes = {}

    # greedy order per walk limit; nested, so the first N are the N-site answer
    ranks, site_rows, totals = {}, {}, {}
    for m in limits:
        print(f"== greedy order, {m} min")
        total, before, cover, demand = optimise.prepare(st, m)
        order = optimise.greedy(cover, demand, max_sites)
        ranks[m] = first_rank(order, cover)
        site_rows[m] = list(zip(order, gains(order, cover, demand)))
        totals[m] = {"before": round(before), "total": round(total)}

    # site details for every candidate used at any limit
    ids = sorted({c for rows in site_rows.values() for c, _ in rows})
    with eng.connect() as con:
        info = {r.id: r for r in con.execute(text(SITES), {"ids": ids})}
        boroughs = [dict(r._mapping) for r in con.execute(text(BOROUGHS))]
        chargers = con.execute(text(CHARGERS)).all()
        opt = con.execute(
            text(OPTIMISED), {"m": st.access.minutes, "p": st.optimise.n_sites}
        ).scalar()
    b_idx = {b["code"]: i for i, b in enumerate(boroughs)}

    sites = {}
    for m, rows in site_rows.items():
        sites[m] = [
            [
                round(info[c].lon, 5),
                round(info[c].lat, 5),
                round(g),
                info[c].name or "Unnamed",
                info[c].kind,
                b_idx.get(info[c].borough, -1),
            ]
            for c, g in rows
        ]
    sizes["sites.json"] = write_json("sites.json", {str(m): v for m, v in sites.items()})

    # OA polygons -> PMTiles; first-reach ranks stay in oas.json, matched by row number i
    oas = gpd.read_postgis(OAS, eng, geom_col="geom", crs=4326)
    for m in limits:
        oas[f"r{m}"] = oas["oa21cd"].map(ranks[m]).astype("Int32")
    tiles = OUT / "oa.pmtiles"
    tiles.unlink(missing_ok=True)
    # tiles carry only what the page reads; zoom 13 is overzoomed beyond that
    small = oas[["demand", "walk_min", "geom"]].copy()
    small.insert(0, "i", pd.array(range(1, len(oas) + 1), dtype="Int32"))  # 1-based row in oas.json
    small["demand"] = small["demand"].round().astype("Int32")
    small.to_file(
        tiles,
        driver="PMTiles",
        layer="oa",
        engine="pyogrio",
        dataset_options={
            "MINZOOM": "8",
            "MAXZOOM": "13",
            "SIMPLIFICATION": "2",
            "SIMPLIFICATION_MAX_ZOOM": "11",
            "NAME": "London OA walk access",
        },
    )
    sizes["oa.pmtiles"] = tiles.stat().st_size

    # compact OA table for borough figures in the browser
    table = pd.DataFrame(oas.drop(columns="geom"))
    rows = [
        [b_idx.get(r.borough, -1), r.demand, None if pd.isna(r.walk_min) else r.walk_min]
        + [None if pd.isna(getattr(r, f"r{m}")) else int(getattr(r, f"r{m}")) for m in limits]
        for r in table.itertuples()
    ]
    sizes["oas.json"] = write_json("oas.json", {"limits": limits, "rows": rows})

    shapes = gpd.read_postgis(BOROUGH_SHAPES, eng, geom_col="geom", crs=4326)
    shapes["geom"] = shapes.geometry.set_precision(1e-5)
    path = OUT / "boroughs.geojson"
    path.unlink(missing_ok=True)
    shapes.to_file(
        path, driver="GeoJSON", engine="pyogrio", layer_options={"COORDINATE_PRECISION": "5"}
    )
    sizes["boroughs.geojson"] = path.stat().st_size

    kinds = {"ac": 0, "rapid": 1}
    sizes["chargers.json"] = write_json(
        "chargers.json",
        [[round(lon, 5), round(lat, 5), kinds.get(k, 0)] for k, lon, lat in chargers],
    )

    summary = {
        "built": date.today().isoformat(),
        "headline": st.access.minutes,
        "limits": limits,
        "max_sites": max_sites,
        "totals": {str(m): v for m, v in totals.items()},
        "boroughs": [
            {
                "code": b["code"],
                "name": b["name"],
                "bbox": [round(b[k], 5) for k in ("x0", "y0", "x1", "y1")],
            }
            for b in boroughs
        ],
        "optimised": None
        if opt is None
        else {
            "n_sites": opt["n_sites"],
            "added": round(opt["added"]),
            "gap_vs_lp": opt.get("gap_vs_lp"),
        },
        "atlas": ATLAS.exists(),
        "atlas_mb": round(ATLAS.stat().st_size / 1e6) if ATLAS.exists() else None,
        "borough_pdfs": BOROUGH_PDFS.is_dir() and any(BOROUGH_PDFS.glob("borough_*.pdf")),
    }
    sizes["summary.json"] = write_json("summary.json", summary)
    if ATLAS.exists():
        shutil.copy2(ATLAS, OUT / ATLAS.name)
        sizes[ATLAS.name] = ATLAS.stat().st_size
    if summary["borough_pdfs"]:
        dest = OUT / "boroughs"
        dest.mkdir(exist_ok=True)
        for f in BOROUGH_PDFS.glob("borough_*.pdf"):
            shutil.copy2(f, dest / f.name)
        sizes["boroughs/*.pdf"] = sum(f.stat().st_size for f in dest.glob("*.pdf"))
    return sizes
