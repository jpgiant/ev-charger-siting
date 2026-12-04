"""Demand, existing supply and candidate sites, built in PostGIS."""

from __future__ import annotations

from sqlalchemy import text

from evsite import db
from evsite.config import SQL_DIR, Settings

STEPS = {
    "demand": "30_demand.sql",
    "supply": "31_supply.sql",
    "candidates": "32_candidates.sql",
}

SUMMARY = {
    "demand": """
        SELECT count(*) AS oas,
               round(sum(households)) AS households,
               round(sum(car_hh)) AS car_hh,
               round(sum(demand)) AS demand,
               round(sum(ev_now)) AS ev_now,
               max(ev_quarter) AS ev_quarter
        FROM model.demand""",
    "supply": """
        SELECT kind, count(*) AS sites, sum(points) AS points,
               sum(records) AS records, count(*) FILTER (WHERE in_london) AS in_london
        FROM model.chargers GROUP BY kind ORDER BY kind""",
    "candidates": """
        SELECT kind, count(*) AS sites, round(avg(snap_m)::numeric, 1) AS mean_snap_m
        FROM model.candidates GROUP BY kind ORDER BY kind""",
}


def params(st: Settings) -> dict[str, str]:
    """Values the SQL steps read from model.params."""
    return {
        "max_kw": str(st.chargers.max_kw),
        "dedupe_m": str(st.chargers.dedupe_m),
        "snap_max_m": str(st.access.snap_max_m),
        "spacing_m": str(st.candidates.street_spacing_m),
        "kinds": ",".join(st.candidates.kinds),
        "street_highways": ",".join(st.candidates.street_highways),
        "car_park_min_m2": str(st.candidates.car_park_min_m2),
        "car_park_min_capacity": str(st.candidates.car_park_min_capacity),
    }


def write_params(con, values: dict[str, str]) -> None:
    con.execute("DROP TABLE IF EXISTS model.params")
    con.execute("CREATE TABLE model.params (k text PRIMARY KEY, v text NOT NULL)")
    with con.cursor() as cur:
        cur.executemany("INSERT INTO model.params VALUES (%s, %s)", list(values.items()))


def run(st: Settings, steps: list[str] | None = None) -> dict[str, list[dict]]:
    """Run model steps in order and return a summary per step."""
    steps = steps or list(STEPS)
    out = {}
    with db.connect(st.db) as con:
        write_params(con, params(st))
        for step in steps:
            print(f"== {step}")
            db.run_sql_file(con, SQL_DIR / STEPS[step])
            con.commit()
    eng = db.engine(st.db)
    with eng.connect() as con:
        for step in steps:
            out[step] = [dict(r) for r in con.execute(text(SUMMARY[step])).mappings()]
    return out
