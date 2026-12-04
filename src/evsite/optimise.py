"""Maximal covering location model for new charger sites, with a greedy baseline."""

from __future__ import annotations

import heapq
import json
import time
from collections import defaultdict

import pulp
from sqlalchemy import text

from evsite import db
from evsite.config import SQL_DIR, Settings

# candidate -> OAs it reaches within the limit, for OAs with no existing charger in reach
COVERAGE = """
SELECT r.site_id AS candidate_id, r.oa21cd, a.demand
FROM model.oa_reach r
JOIN results.oa_access a USING (oa21cd)
WHERE r.site_type = 'candidate'
  AND r.seconds <= :limit_s
  AND (a.nearest_s IS NULL OR a.nearest_s > :limit_s)
  AND a.demand > 0
"""

TOTALS = """
SELECT sum(demand) AS total,
       sum(demand) FILTER (WHERE nearest_s <= :limit_s) AS covered
FROM results.oa_access
"""

SOLVERS = {"CBC": ["PULP_CBC_CMD", "COIN_CMD"], "HIGHS": ["HiGHS", "HiGHS_CMD"]}


def load(eng, limit_s: float) -> tuple[dict[int, set[str]], dict[str, float]]:
    """Coverage sets per candidate and demand per uncovered OA."""
    cover: dict[int, set[str]] = defaultdict(set)
    demand: dict[str, float] = {}
    with eng.connect() as con:
        for cand, oa, d in con.execute(text(COVERAGE), {"limit_s": limit_s}):
            cover[int(cand)].add(oa)
            demand[oa] = float(d)
    return dict(cover), demand


def dedupe(cover: dict[int, set[str]]) -> dict[int, set[str]]:
    """Keep one candidate (lowest id) per identical coverage set."""
    seen: dict[frozenset, int] = {}
    for c in sorted(cover):
        seen.setdefault(frozenset(cover[c]), c)
    return {c: cover[c] for c in seen.values()}


def value(sites, cover: dict[int, set[str]], demand: dict[str, float]) -> float:
    covered = set().union(*(cover[s] for s in sites)) if sites else set()
    return sum(demand[a] for a in covered)


def greedy(cover: dict[int, set[str]], demand: dict[str, float], p: int) -> list[int]:
    """Repeatedly add the site with the largest gain (lazy evaluation)."""
    covered: set[str] = set()
    heap = [(-sum(demand[a] for a in oas), c) for c, oas in cover.items()]
    heapq.heapify(heap)
    chosen: list[int] = []
    while heap and len(chosen) < p:
        neg, c = heapq.heappop(heap)
        gain = sum(demand[a] for a in cover[c] - covered)
        # stale gain: push back with the current value unless it still leads
        if heap and gain < -heap[0][0] - 1e-9:
            heapq.heappush(heap, (-gain, c))
            continue
        if gain <= 0:
            break
        chosen.append(c)
        covered |= cover[c]
    return chosen


def rank(sites, cover: dict[int, set[str]], demand: dict[str, float]) -> list[tuple[int, float]]:
    """Order chosen sites by marginal gain within the set; returns (site, added demand)."""
    covered: set[str] = set()
    left, out = list(sites), []
    while left:
        gains = {c: sum(demand[a] for a in cover[c] - covered) for c in left}
        best = max(left, key=lambda c: (gains[c], -c))
        out.append((best, gains[best]))
        covered |= cover[best]
        left.remove(best)
    return out


def solver(name: str, time_limit: float, gap: float):
    available = set(pulp.listSolvers(onlyAvailable=True))
    for s in SOLVERS.get(name.upper(), [name]):
        if s in available:
            return pulp.getSolver(s, msg=False, timeLimit=time_limit, gapRel=gap)
    raise RuntimeError(
        f"no {name} solver available to PuLP (found {sorted(available) or 'none'}); "
        'install CBC with `pip install "pulp[cbc]"` or conda-forge `coin-or-cbc`'
    )


def _var(prob, name: str, cat: str):
    """0-1 variable; PuLP 4 creates variables on the problem, earlier versions directly."""
    if hasattr(prob, "add_variable"):
        return prob.add_variable(name, lowBound=0, upBound=1, cat=cat)
    return pulp.LpVariable(name, 0, 1, cat)


def _status(result) -> str:
    """Solve status name; PuLP 4 returns a stats object, earlier versions an int code."""
    s = getattr(result, "status", None)
    if s is not None:
        return getattr(s, "name", str(s))
    return pulp.LpStatus[result]


def mclp(
    cover: dict[int, set[str]],
    demand: dict[str, float],
    p: int,
    slv,
    relax: bool = False,
) -> tuple[list[int], float, str]:
    """Maximal covering: choose p sites to maximise covered demand. relax=True gives the LP bound."""
    cat = "Continuous" if relax else "Binary"
    reaches: dict[str, list[int]] = defaultdict(list)
    for c, oas in cover.items():
        for a in oas:
            reaches[a].append(c)
    prob = pulp.LpProblem("mclp", pulp.LpMaximize)
    x = {c: _var(prob, f"x_{c}", cat) for c in cover}
    y = {a: _var(prob, f"y_{i}", cat) for i, a in enumerate(reaches)}
    prob += pulp.lpSum(demand[a] * y[a] for a in reaches)
    prob += pulp.lpSum(x.values()) == min(p, len(x))
    for a, cs in reaches.items():
        prob += y[a] <= pulp.lpSum(x[c] for c in cs)
    status = _status(prob.solve(slv))
    chosen = [c for c in cover if (x[c].value() or 0) > 0.5]
    return chosen, float(pulp.value(prob.objective) or 0), status


def save(con, params: dict, ranked, cover, demand) -> int:
    """Insert a run with its sites and newly covered OAs; returns run_id."""
    run_id = con.execute(
        "INSERT INTO results.run (params) VALUES (%s) RETURNING run_id", (json.dumps(params),)
    ).fetchone()[0]
    covered: set[str] = set()
    cum = 0.0
    with con.cursor() as cur:
        for i, (c, gain) in enumerate(ranked, 1):
            cum += gain
            cur.execute(
                "INSERT INTO results.sites (run_id, rank, candidate_id, added_demand, cum_demand) "
                "VALUES (%s, %s, %s, %s, %s)",
                (run_id, i, c, gain, cum),
            )
            new = sorted(cover[c] - covered)
            covered |= cover[c]
            cur.executemany(
                "INSERT INTO results.oa_gain (run_id, oa21cd, candidate_id) VALUES (%s, %s, %s)",
                [(run_id, a, c) for a in new],
            )
    return run_id


def prepare(st: Settings, minutes: int):
    """Demand totals and deduplicated coverage for one walk limit."""
    if minutes not in st.access.limits:
        raise RuntimeError(
            f"{minutes} min was not computed by `evsite access`; available: {st.access.limits}"
        )
    limit_s = st.access.seconds(minutes)
    eng = db.engine(st.db)
    with eng.connect() as con:
        tot = con.execute(text(TOTALS), {"limit_s": limit_s}).mappings().one()
    total, before = float(tot["total"]), float(tot["covered"] or 0)
    cover, demand = load(eng, limit_s)
    n_all = len(cover)
    cover = dedupe(cover)
    print(
        f"{n_all:,} candidates reach {len(demand):,} uncovered OAs; "
        f"{len(cover):,} after removing identical coverage sets"
    )
    return total, before, cover, demand


def run(st: Settings, minutes: int | None = None, n_sites: int | None = None) -> list[dict]:
    """Solve the optimiser and the greedy baseline for one walk limit; save both."""
    o = st.optimise
    minutes = minutes or st.access.minutes
    p = n_sites or o.n_sites
    total, before, cover, demand = prepare(st, minutes)

    slv = solver(o.solver, o.time_limit_s, o.gap_rel)
    t0 = time.time()
    _, bound, _ = mclp(cover, demand, p, slv, relax=True)
    chosen, obj, status = mclp(cover, demand, p, slv)
    secs = time.time() - t0
    gap = (bound - obj) / bound if bound else 0.0
    g = greedy(cover, demand, p)

    base = {
        "minutes": minutes,
        "n_sites": p,
        "solver": o.solver,
        "demand_total": total,
        "covered_before": before,
    }
    plans = [
        (
            "optimiser",
            chosen,
            {
                "status": status,
                "objective": obj,
                "lp_bound": bound,
                "gap_vs_lp": gap,
                "seconds": round(secs, 1),
            },
        ),
        ("greedy", g, {"objective": value(g, cover, demand)}),
    ]
    out = []
    with db.connect(st.db) as con:
        db.run_sql_file(con, SQL_DIR / "50_results.sql")
        for method, sites, extra in plans:
            ranked = rank(sites, cover, demand)
            added = sum(gn for _, gn in ranked)
            params = base | extra | {"method": method, "added": added}
            run_id = save(con, params, ranked, cover, demand)
            out.append(
                params
                | {
                    "run_id": run_id,
                    "pct_before": 100 * before / total,
                    "pct_after": 100 * (before + added) / total,
                }
            )
        con.commit()
    return out


CURVE = """
CREATE TABLE IF NOT EXISTS results.curve (
    minutes      integer NOT NULL,
    n_sites      integer NOT NULL,
    method       text NOT NULL,
    added        float8 NOT NULL,
    pct_after    float8 NOT NULL,
    gap_vs_lp    float8,
    seconds      float8,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (minutes, n_sites, method)
)
"""


def curve(st: Settings, sizes: list[int], minutes: int | None = None) -> list[dict]:
    """Coverage after p new sites for several p; optimiser and greedy at each point."""
    o = st.optimise
    minutes = minutes or st.access.minutes
    total, before, cover, demand = prepare(st, minutes)
    slv = solver(o.solver, o.time_limit_s, o.gap_rel)
    rows = [
        {
            "minutes": minutes,
            "n_sites": 0,
            "method": m,
            "added": 0.0,
            "pct_after": 100 * before / total,
            "gap_vs_lp": None,
            "seconds": None,
        }
        for m in ("optimiser", "greedy")
    ]
    for p in sorted(sizes):
        t0 = time.time()
        _, bound, _ = mclp(cover, demand, p, slv, relax=True)
        _, obj, _ = mclp(cover, demand, p, slv)
        secs = round(time.time() - t0, 1)
        g = value(greedy(cover, demand, p), cover, demand)
        for method, added, gap, s in (
            ("optimiser", obj, (bound - obj) / bound if bound else 0.0, secs),
            ("greedy", g, None, None),
        ):
            rows.append(
                {
                    "minutes": minutes,
                    "n_sites": p,
                    "method": method,
                    "added": added,
                    "pct_after": 100 * (before + added) / total,
                    "gap_vs_lp": gap,
                    "seconds": s,
                }
            )
        print(
            f"  {p:>5} sites: {100 * (before + obj) / total:.1f}% "
            f"(greedy {100 * (before + g) / total:.1f}%), {secs} s",
            flush=True,
        )
    with db.connect(st.db) as con:
        con.execute(CURVE)
        with con.cursor() as cur:
            cur.executemany(
                "INSERT INTO results.curve (minutes, n_sites, method, added, pct_after, "
                "gap_vs_lp, seconds) VALUES (%(minutes)s, %(n_sites)s, %(method)s, %(added)s, "
                "%(pct_after)s, %(gap_vs_lp)s, %(seconds)s) "
                "ON CONFLICT (minutes, n_sites, method) DO UPDATE SET added = EXCLUDED.added, "
                "pct_after = EXCLUDED.pct_after, gap_vs_lp = EXCLUDED.gap_vs_lp, "
                "seconds = EXCLUDED.seconds, created_at = now()",
                rows,
            )
        con.commit()
    return rows
