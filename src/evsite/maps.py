"""Map tables for QGIS and the web (results.map_*), for one optimiser run."""

from __future__ import annotations

from evsite import db
from evsite.config import SQL_DIR, Settings

LATEST = """
    SELECT max(run_id) FROM results.run
    WHERE params ->> 'method' = %s AND (params ->> 'minutes')::int = %s
"""

SUMMARY = """
    SELECT (SELECT count(*) FROM results.map_oa) AS oas,
           (SELECT count(*) FROM results.map_sites) AS sites,
           (SELECT count(*) FROM results.map_chargers) AS chargers,
           (SELECT count(*) FROM results.map_borough) AS boroughs
"""


def pick_run(con, minutes: int, method: str = "optimiser") -> int:
    """Latest run of a method at a walk limit."""
    run_id = con.execute(LATEST, (method, minutes)).fetchone()[0]
    if run_id is None:
        raise RuntimeError(f"no {method} run at {minutes} min; run `evsite optimise` first")
    return run_id


def run(st: Settings, run_id: int | None = None) -> dict:
    """Build results.map_* for a run (default: latest optimiser run at the headline limit)."""
    with db.connect(st.db) as con:
        run_id = run_id or pick_run(con, st.access.minutes)
        con.execute("DROP TABLE IF EXISTS results.map_run")
        con.execute("CREATE TABLE results.map_run (run_id integer NOT NULL)")
        con.execute("INSERT INTO results.map_run VALUES (%s)", (run_id,))
        db.run_sql_file(con, SQL_DIR / "60_maps.sql")
        con.commit()
        oas, sites, chargers, boroughs = con.execute(SUMMARY).fetchone()
    return {
        "run_id": run_id,
        "oas": oas,
        "sites": sites,
        "chargers": chargers,
        "boroughs": boroughs,
    }
