"""Walk times from OA centroids to existing chargers and candidate sites (pgRouting)."""

from __future__ import annotations

import time

from sqlalchemy import text

from evsite import db, model
from evsite.config import SQL_DIR, Settings

BATCH = 500  # start nodes per pgr_drivingDistance call

# start nodes ordered by position so each batch covers a compact area
STARTS = """
SELECT n.id, ST_X(n.geom), ST_Y(n.geom)
FROM net.nodes n
WHERE n.id IN (SELECT DISTINCT node_id FROM model.demand WHERE node_id IS NOT NULL)
ORDER BY ST_GeoHash(ST_Transform(n.geom, 4326), 6), n.id
"""

REACH = """
INSERT INTO model.node_reach (start_node, node, seconds)
SELECT d.start_vid, d.node, d.agg_cost
FROM pgr_drivingDistance(%(edges)s, %(starts)s::bigint[], %(max_s)s, equicost => false) d
WHERE d.node IN (SELECT node_id FROM model.site_nodes)
"""

SUMMARY = """
SELECT count(*) AS oas,
       round((100 * sum(demand) FILTER (WHERE nearest_s <= 180) / sum(demand))::numeric, 1) AS pct_3,
       round((100 * sum(demand) FILTER (WHERE covered) / sum(demand))::numeric, 1) AS pct_headline,
       round((100 * sum(demand) FILTER (WHERE nearest_s <= 600) / sum(demand))::numeric, 1) AS pct_10,
       count(*) FILTER (WHERE NOT covered AND demand > 0) AS uncovered_oas,
       round(sum(demand) FILTER (WHERE NOT covered)::numeric) AS uncovered_demand,
       (SELECT count(*) FROM model.oa_reach) AS reach_rows,
       (SELECT count(*) FROM model.coverage) AS coverage_rows,
       (SELECT count(DISTINCT candidate_id) FROM model.coverage) AS useful_candidates
FROM results.oa_access
"""


def access_params(st: Settings) -> dict[str, str]:
    a = st.access
    return {
        "walk_speed": str(a.walk_speed_mps),
        "headline_s": str(a.seconds()),
        "max_s": str(max(a.seconds(m) for m in a.limits)),
    }


def batches(rows: list[tuple], size: int = BATCH):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def edges_sql(xs: list[float], ys: list[float], pad: float) -> str:
    """Edge query limited to the batch extent plus the walk radius."""
    x0, y0, x1, y1 = min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
    return (
        "SELECT id, source, target, cost, reverse_cost FROM net.edges "
        f"WHERE geom && ST_MakeEnvelope({x0:.0f}, {y0:.0f}, {x1:.0f}, {y1:.0f}, 27700)"
    )


def run(st: Settings) -> dict:
    """Build node_reach in batches, then OA reach, today's access and coverage."""
    values = model.params(st) | access_params(st)
    max_s = float(values["max_s"])
    pad = max_s * st.access.walk_speed_mps + 100  # walk radius plus a margin
    with db.connect(st.db) as con:
        model.write_params(con, values)
        db.run_sql_file(con, SQL_DIR / "40_sites.sql")
        con.commit()
        starts = con.execute(STARTS).fetchall()
        t0 = time.time()
        n = len(starts)
        for i, b in enumerate(batches(starts), 1):
            ids = [r[0] for r in b]
            sql = edges_sql([r[1] for r in b], [r[2] for r in b], pad)
            con.execute(REACH, {"edges": sql, "starts": ids, "max_s": max_s})
            con.commit()
            done = min(i * BATCH, n)
            print(f"  {done:,}/{n:,} start nodes, {time.time() - t0:,.0f} s", flush=True)
        print("== access tables")
        db.run_sql_file(con, SQL_DIR / "41_access.sql")
        con.commit()
    with db.engine(st.db).connect() as con:
        return dict(con.execute(text(SUMMARY)).mappings().one())
