"""Walking network from OSM ways, split at shared nodes and loaded for pgRouting."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pyogrio
import shapely
from sqlalchemy import text

from evsite import db
from evsite.config import RAW_DIR, SQL_DIR, Settings


def walk_ways(
    pbf: Path, highways: list[str], foot_no: list[str], access_no: list[str], foot_ok: list[str]
) -> gpd.GeoDataFrame:
    """OSM ways usable on foot, as lon/lat lines."""
    values = ", ".join(f"'{h}'" for h in highways)
    g = pyogrio.read_dataframe(
        pbf,
        layer="lines",
        where=f"highway IN ({values})",
        columns=["osm_id", "highway", "name", "other_tags"],
    )
    tags = g["other_tags"].fillna("")
    foot = tags.str.extract(r'"foot"=>"([^"]*)"')[0]
    access = tags.str.extract(r'"access"=>"([^"]*)"')[0]
    # foot=yes overrides a general access restriction
    blocked = foot.isin(foot_no) | (access.isin(access_no) & ~foot.isin(foot_ok))
    g = g[~blocked & g.geometry.notna()].copy()
    g["osm_id"] = g["osm_id"].astype("int64")
    return g.drop(columns="other_tags").reset_index(drop=True)


def split_ways(ways: gpd.GeoDataFrame, crs: int) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Edges between junctions and their end nodes.

    A vertex is a junction when it is a way end or is shared by two or more ways.
    Vertices are matched on lon/lat rounded to 1e-7 degrees, i.e. OSM node precision.
    """
    coords, way = shapely.get_coordinates(ways.geometry.values, return_index=True)
    keys = np.round(coords * 1e7).astype(np.int64)
    _, first_pos, node = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    node = node.ravel()

    # number of distinct ways through each vertex
    pairs = np.unique(np.column_stack([node, way]), axis=0)
    n_ways = np.bincount(pairs[:, 0], minlength=len(first_pos))

    first = np.r_[True, way[1:] != way[:-1]]
    last = np.r_[way[1:] != way[:-1], True]
    split = first | last | (n_ways[node] >= 2)
    inner = split & ~first & ~last

    # inner junctions appear twice: end of one edge and start of the next
    exp = np.repeat(np.arange(len(coords)), 1 + inner)
    start = first[exp] | np.r_[False, exp[1:] == exp[:-1]]
    seg = np.cumsum(start) - 1
    starts = np.flatnonzero(start)
    ends = np.r_[starts[1:] - 1, len(exp) - 1]

    lines = shapely.linestrings(coords[exp], indices=seg)
    src, tgt, w = node[exp[starts]], node[exp[ends]], way[exp[starts]]
    edges = gpd.GeoDataFrame(
        {
            "source": src + 1,
            "target": tgt + 1,
            "osm_id": ways["osm_id"].to_numpy()[w],
            "highway": ways["highway"].to_numpy()[w],
            "name": ways["name"].to_numpy()[w],
        },
        geometry=lines,
        crs=ways.crs,
    ).to_crs(crs)
    edges["length_m"] = edges.geometry.length
    edges = edges[edges["length_m"] > 0.01].reset_index(drop=True)
    edges.insert(0, "id", np.arange(1, len(edges) + 1))

    used = np.unique(np.r_[edges["source"], edges["target"]]) - 1
    nodes = gpd.GeoDataFrame(
        {"id": used + 1},
        geometry=shapely.points(coords[first_pos[used]]),
        crs=ways.crs,
    ).to_crs(crs)
    return edges, nodes


def build(st: Settings, eng) -> dict:
    """Build net.edges and net.nodes, label components and snap OA centroids."""
    pbf = RAW_DIR / st.sources.osm_pbf.rsplit("/", 1)[-1]
    if not pbf.exists():
        raise FileNotFoundError(f"{pbf.name} missing; run `evsite ingest --only osm` first")
    nw = st.network

    ways = walk_ways(pbf, nw.highways, nw.foot_no, nw.access_no, nw.foot_ok)
    print(f"walkable ways: {len(ways):,}")
    # keep whole ways that touch London plus the edge buffer
    area = gpd.read_postgis("SELECT geom FROM ref.borough", eng, crs=st.area.crs)
    area = area.dissolve().buffer(st.area.buffer_m).to_crs(4326).iloc[0]
    shapely.prepare(area)
    ways = ways[ways.intersects(area)]

    edges, nodes = split_ways(ways, st.area.crs)
    edges["cost"] = edges["length_m"] / st.access.walk_speed_mps  # seconds
    edges["reverse_cost"] = edges["cost"]  # walking is two-way
    print(f"edges: {len(edges):,}, nodes: {len(nodes):,}")

    for gdf, table in ((nodes, "nodes"), (edges, "edges")):
        gdf.rename_geometry("geom").to_postgis(
            table, eng, schema="net", if_exists="replace", index=False, chunksize=50_000
        )

    # indexes, components (pgRouting) and centroid snapping
    with db.connect(st.db) as con:
        db.run_sql_file(con, SQL_DIR / "20_network.sql")
        con.commit()
    with eng.connect() as con:
        row = con.execute(text(SUMMARY), {"snap_max_m": st.access.snap_max_m}).mappings().one()
    return dict(row)


SUMMARY = """
SELECT
    (SELECT count(*) FROM net.edges) AS edges,
    (SELECT count(*) FROM net.nodes) AS nodes,
    (SELECT count(DISTINCT component) FROM net.nodes) AS components,
    (SELECT round(100.0 * avg(main::int), 1) FROM net.nodes) AS main_pct,
    (SELECT round(sum(length_m)::numeric / 1000) FROM net.edges) AS km,
    (SELECT count(*) FROM net.oa_snap) AS oa_snapped,
    (SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY snap_m)::numeric, 1)
       FROM net.oa_snap) AS snap_median_m,
    (SELECT count(*) FROM net.oa_snap WHERE snap_m > :snap_max_m) AS snap_far
"""
