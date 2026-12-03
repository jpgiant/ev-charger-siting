"""Load source data into the raw and ref schemas."""

from __future__ import annotations

import json
import os

import geopandas as gpd
import pandas as pd
from sqlalchemy import text

from evsite import db, ocm, ons, osm, tables
from evsite.config import RAW_DIR, Settings
from evsite.http import download, session

STEPS = ["boundaries", "census", "dft", "osm", "ocm"]

LICENCE = {
    "ons": "OGL v3; contains OS data (c) Crown copyright and database right",
    "census": "OGL v3, Office for National Statistics",
    "dft": "OGL v3, Department for Transport",
    "osm": "ODbL, (c) OpenStreetMap contributors",
    "ocm": "CC BY 4.0 for user-contributed data; imported providers keep their own terms",
}


def _log(eng, source: str, url: str, rows: int, licence: str, note: str = "") -> None:
    """Record a load in raw.source_log."""
    with eng.begin() as con:
        con.execute(
            text(
                "INSERT INTO raw.source_log (source, url, rows, licence, note) "
                "VALUES (:s, :u, :r, :l, :n)"
            ),
            {"s": source, "u": url, "r": rows, "l": LICENCE[licence], "n": note},
        )
    print(f"{source}: {rows:,} rows")


def _write(gdf: gpd.GeoDataFrame, eng, schema: str, table: str) -> None:
    """Replace a PostGIS table; geometry column named geom."""
    gdf = gdf.rename_geometry("geom") if gdf.geometry.name != "geom" else gdf
    gdf.to_postgis(table, eng, schema=schema, if_exists="replace", index=False)


def _london(eng, crs: int) -> gpd.GeoDataFrame:
    return gpd.read_postgis("SELECT code, name, geom FROM ref.borough", eng, crs=crs)


def borough_from_lsoa_name(names: pd.Series, lad: pd.DataFrame) -> pd.Series:
    """LAD code from an LSOA name such as 'Camden 001A'; NaN outside the given LADs."""
    lookup = dict(zip(lad["name"], lad["code"]))
    return names.str.rsplit(" ", n=1).str[0].map(lookup)


def boundaries(st: Settings, eng, s, refresh: bool) -> None:
    src = st.sources
    # find each layer by title on ArcGIS Online unless a URL is fixed in settings
    picked, url = {}, {}
    for k in ("lad", "oa", "lsoa", "pwc"):
        layer = src.ons.layers[k]
        if layer.url:
            picked[k], base = layer.url, layer.url
        else:
            item = ons.pick_item(ons.search_items(s, src.ons.portal, src.ons.orgid, layer.query), layer.title)
            picked[k], base = item["title"], item["url"]
        url[k] = ons.layer_url(base)
        print(f"ONS {k}: {picked[k]}")

    # boroughs: LAD codes starting E09
    lad_fields = ons.layer_fields(s, url["lad"])
    code, name = ons.field(lad_fields, r"LAD\d{2}CD"), ons.field(lad_fields, r"LAD\d{2}NM")
    lad = ons.query(s, url["lad"], where=f"{code} LIKE '{st.area.lad_prefix}%'")
    lad = lad[[code, name, "geometry"]].rename(columns={code: "code", name: "name"}).to_crs(st.area.crs)
    if lad.empty:
        raise RuntimeError("no boroughs returned")
    _write(lad, eng, "ref", "borough")
    _log(eng, "ons.borough", url["lad"], len(lad), "ons", picked["lad"])

    # London outline and its lon/lat box, used to limit the small-area queries
    area = lad.dissolve()
    bbox = tuple(area.to_crs(4326).total_bounds)

    # LSOAs; borough from the name prefix, which avoids edge effects of the generalised outline
    lsoa = ons.query(s, url["lsoa"], bbox=bbox)
    lc, ln = ons.field(list(lsoa.columns), r"LSOA21CD"), ons.field(list(lsoa.columns), r"LSOA21NM")
    lsoa = lsoa[[lc, ln, "geometry"]].rename(columns={lc: "lsoa21cd", ln: "lsoa21nm"}).to_crs(st.area.crs)
    lsoa["lad_code"] = borough_from_lsoa_name(lsoa["lsoa21nm"], lad)
    lsoa = lsoa[lsoa["lad_code"].notna()]

    # OA polygons carry their LSOA code; the inner merge drops OAs outside London
    oa = ons.query(s, url["oa"], bbox=bbox)
    oc, olc = ons.field(list(oa.columns), r"OA21CD"), ons.field(list(oa.columns), r"LSOA21CD")
    oa = oa[[oc, olc, "geometry"]].rename(columns={oc: "oa21cd", olc: "lsoa21cd"}).to_crs(st.area.crs)
    oa = oa.merge(pd.DataFrame(lsoa[["lsoa21cd", "lad_code"]]), on="lsoa21cd")

    # OA population-weighted centroids, matched by code
    pwc = ons.query(s, url["pwc"], bbox=bbox)
    pc = ons.field(list(pwc.columns), r"OA21CD|CODE")
    pwc = pwc[[pc, "geometry"]].rename(columns={pc: "oa21cd"}).to_crs(st.area.crs)
    pwc = pwc.merge(pd.DataFrame(oa[["oa21cd", "lsoa21cd", "lad_code"]]), on="oa21cd")
    missing = len(oa) - len(pwc)
    if missing:
        print(f"warning: {missing} OAs without a centroid")

    _write(lsoa, eng, "ref", "lsoa")
    _write(oa, eng, "ref", "oa")
    _write(pwc, eng, "ref", "oa_pwc")
    _log(eng, "ons.lsoa", url["lsoa"], len(lsoa), "ons", picked["lsoa"])
    _log(eng, "ons.oa", url["oa"], len(oa), "ons", picked["oa"])
    _log(eng, "ons.oa_pwc", url["pwc"], len(pwc), "ons", picked["pwc"])


def census(st: Settings, eng, s, refresh: bool) -> None:
    with eng.connect() as con:
        oas = {r[0] for r in con.execute(text("SELECT oa21cd FROM ref.oa"))}
    if not oas:
        raise RuntimeError("ref.oa is empty; run the boundaries step first")
    for t in st.sources.census_tables:
        url = f"{st.sources.nomis_base}/census2021-{t}.zip"
        path = download(s, url, RAW_DIR / f"census2021-{t}.zip", refresh)
        df = tables.census_oa(path)
        df = df[df["oa21cd"].isin(oas)]  # London OAs only
        df.to_sql(f"census_{t}", eng, schema="raw", if_exists="replace", index=False)
        _log(eng, f"census_{t}", url, len(df), "census")


def dft(st: Settings, eng, s, refresh: bool) -> None:
    src = st.sources
    # asset URLs change with each release; read the current one from GOV.UK
    r = s.get(src.dft_page, timeout=60)
    r.raise_for_status()
    url = tables.find_asset_url(r.text, src.dft_table)
    path = download(s, url, RAW_DIR / f"{src.dft_table}.csv", refresh)
    with eng.connect() as con:
        lsoas = {x[0] for x in con.execute(text("SELECT lsoa21cd FROM ref.lsoa"))}
    long = tables.veh_long(pd.read_csv(path, dtype=str), lsoas, src.dft_from)
    table = src.dft_table.lower().removeprefix("df_")
    long.to_sql(table, eng, schema="raw", if_exists="replace", index=False, chunksize=50_000)
    _log(eng, f"dft_{table}", url, len(long), "dft", f"from {src.dft_from}")


def _clip(gdf: gpd.GeoDataFrame, st: Settings, eng) -> gpd.GeoDataFrame:
    """Keep features within London plus the edge buffer."""
    area = _london(eng, st.area.crs).dissolve().buffer(st.area.buffer_m)
    return gdf[gdf.within(area.iloc[0])]


def osm_data(st: Settings, eng, s, refresh: bool) -> None:
    url = st.sources.osm_pbf
    pbf = download(s, url, RAW_DIR / url.rsplit("/", 1)[-1], refresh)
    # tags go in as JSON text, then the column becomes jsonb
    ch = _clip(osm.chargers(pbf), st, eng)
    ch["tags"] = ch["tags"].map(json.dumps)
    _write(ch, eng, "raw", "osm_chargers")
    _log(eng, "osm.chargers", url, len(ch), "osm")
    pois = _clip(osm.pois(pbf), st, eng)
    pois["tags"] = pois["tags"].map(json.dumps)
    _write(pois, eng, "raw", "osm_pois")
    _log(eng, "osm.pois", url, len(pois), "osm")
    with eng.begin() as con:
        for t in ("osm_chargers", "osm_pois"):  # text -> jsonb
            con.execute(text(f"ALTER TABLE raw.{t} ALTER COLUMN tags TYPE jsonb USING tags::jsonb"))


def ocm_data(st: Settings, eng, s, refresh: bool) -> None:
    key = os.environ.get("OCM_API_KEY")
    if not key:
        print("OCM_API_KEY not set; Open Charge Map skipped")
        return
    area = _london(eng, st.area.crs).dissolve().buffer(st.area.buffer_m).to_crs(4326)
    pois = ocm.fetch(s, st.sources.ocm_api, key, tuple(area.total_bounds))
    # raw response kept for reference
    cache = RAW_DIR / "ocm_london.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(pois), encoding="utf-8")
    g = _clip(ocm.to_frame(pois).to_crs(st.area.crs), st, eng)
    _write(g, eng, "raw", "ocm_chargers")
    with eng.begin() as con:
        con.execute(
            text("ALTER TABLE raw.ocm_chargers ALTER COLUMN connections TYPE jsonb USING connections::jsonb")
        )
    _log(eng, "ocm.chargers", st.sources.ocm_api, len(g), "ocm")


RUNNERS = {
    "boundaries": boundaries,
    "census": census,
    "dft": dft,
    "osm": osm_data,
    "ocm": ocm_data,
}


def run(st: Settings, steps: list[str] | None = None, refresh: bool = False) -> None:
    """Run ingest steps in order; boundaries must exist before the others."""
    eng = db.engine(st.db)
    s = session(st.sources.user_agent)
    for step in steps or STEPS:
        print(f"== {step}")
        RUNNERS[step](st, eng, s, refresh)
