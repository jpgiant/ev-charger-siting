"""OSM extract reading through GDAL's OSM driver (pyogrio)."""

from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

_HSTORE = re.compile(r'"((?:[^"\\]|\\.)*)"=>"((?:[^"\\]|\\.)*)"')

# (kind, key, value) of POIs kept as candidate hosts
POI_KINDS = [
    ("car_park", "amenity", "parking"),
    ("retail", "shop", "supermarket"),
    ("civic", "amenity", "library"),
]
# keys that GDAL's default osmconf.ini exposes as columns on the multipolygons layer
POLY_COLUMNS = {"amenity", "shop"}


def parse_hstore(text: str | float | None) -> dict[str, str]:
    """Parse GDAL other_tags ('"k"=>"v","k2"=>"v2"') into a dict; null/NaN gives {}."""
    if not isinstance(text, str) or not text:
        return {}
    return {k.replace('\\"', '"'): v.replace('\\"', '"') for k, v in _HSTORE.findall(text)}


def _tags(row: pd.Series, columns: list[str]) -> dict[str, str]:
    tags = parse_hstore(row.get("other_tags"))
    for c in columns:
        v = row.get(c)
        if isinstance(v, str) and v:
            tags[c] = v
    return tags


def _read(pbf: Path, layer: str, where: str) -> gpd.GeoDataFrame:
    return pyogrio.read_dataframe(pbf, layer=layer, where=where)


def _select(pbf: Path, key: str, value: str) -> gpd.GeoDataFrame:
    """Nodes and areas carrying key=value, as points with tags."""
    # nodes: the tag sits in other_tags
    like = f"other_tags LIKE '%\"{key}\"=>\"{value}\"%'"
    pts = _read(pbf, "points", like)
    pts["osm_id"] = pts["osm_id"].astype("int64")
    pts["osm_type"] = "node"
    pts["area_m2"] = 0.0

    # closed ways and relations: amenity/shop are real columns on this layer
    poly_where = f"{key} = '{value}'" if key in POLY_COLUMNS else like
    polys = _read(pbf, "multipolygons", poly_where)
    polys["osm_id"] = polys["osm_id"].fillna(polys["osm_way_id"]).astype("int64")
    polys["osm_type"] = polys["osm_way_id"].notna().map({True: "way", False: "relation"})
    polys = polys.to_crs(27700)
    polys["area_m2"] = polys.geometry.area
    polys["geometry"] = polys.geometry.representative_point()  # point inside the area

    cols = ["osm_id", "osm_type", "name", "area_m2", "geometry"]
    frames = []
    for df, extra in ((pts.to_crs(27700), []), (polys, sorted(POLY_COLUMNS))):
        if df.empty:
            continue
        df = df.copy()
        df["tags"] = [_tags(r, extra) for _, r in df.iterrows()]
        frames.append(df[cols + ["tags"]])
    if not frames:
        return gpd.GeoDataFrame(columns=cols + ["tags"], geometry="geometry", crs=27700)
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs=27700)


def chargers(pbf: Path) -> gpd.GeoDataFrame:
    return _select(pbf, "amenity", "charging_station")


def pois(pbf: Path) -> gpd.GeoDataFrame:
    frames = []
    for kind, key, value in POI_KINDS:
        g = _select(pbf, key, value)
        g.insert(0, "kind", kind)
        frames.append(g)
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs=27700)
