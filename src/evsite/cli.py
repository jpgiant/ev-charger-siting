"""Command line entry point."""

from __future__ import annotations

import argparse
import sys

import psycopg

from evsite import db, ingest, model, network, ons
from evsite.config import load_dotenv, load_settings
from evsite.http import session


def cmd_db_init(args, settings) -> int:
    try:
        info = db.init(settings.db)
    except psycopg.OperationalError as e:
        print(f"cannot connect to PostgreSQL: {e}".strip(), file=sys.stderr)
        print("check the server is running and PGPASSWORD is set in .env", file=sys.stderr)
        return 1
    state = "created" if info["created"] else "already existed"
    name = db.conninfo(settings.db)["dbname"]
    print(f"database {name} {state}")
    print(f"PostgreSQL {info['postgres']}, PostGIS {info['postgis']}, pgRouting {info['pgrouting']}")
    print(f"schemas: {', '.join(info['schemas'])}")
    return 0


def cmd_db_info(args, settings) -> int:
    try:
        with db.connect(settings.db) as con:
            info = db.versions(con)
    except psycopg.OperationalError as e:
        print(f"cannot connect to PostgreSQL: {e}".strip(), file=sys.stderr)
        return 1
    except psycopg.errors.UndefinedFunction:
        print("PostGIS or pgRouting missing; run `evsite db init`", file=sys.stderr)
        return 1
    print(f"PostgreSQL {info['postgres']}, PostGIS {info['postgis']}, pgRouting {info['pgrouting']}")
    print(f"schemas: {', '.join(info['schemas']) or 'none'}")
    return 0


def cmd_ingest(args, settings) -> int:
    try:
        ingest.run(settings, args.only, args.refresh)
    except psycopg.OperationalError as e:
        print(f"cannot connect to PostgreSQL: {e}".strip(), file=sys.stderr)
        return 1
    return 0


def cmd_network(args, settings) -> int:
    try:
        s = network.build(settings, db.engine(settings.db))
    except psycopg.OperationalError as e:
        print(f"cannot connect to PostgreSQL: {e}".strip(), file=sys.stderr)
        return 1
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"network: {s['edges']:,} edges, {s['nodes']:,} nodes, {s['km']:,} km")
    print(f"components: {s['components']:,}; largest holds {s['main_pct']}% of nodes")
    print(f"OA centroids snapped: {s['oa_snapped']:,}, median {s['snap_median_m']} m, "
          f"{s['snap_far']:,} over {settings.access.snap_max_m:g} m")
    return 0


def cmd_model(args, settings) -> int:
    try:
        summary = model.run(settings, args.only)
    except psycopg.OperationalError as e:
        print(f"cannot connect to PostgreSQL: {e}".strip(), file=sys.stderr)
        return 1
    except psycopg.errors.UndefinedTable as e:
        print(f"missing input table; run ingest and network first: {e}".strip(), file=sys.stderr)
        return 1
    for step, rows in summary.items():
        print(f"-- {step}")
        for r in rows:
            print("   " + ", ".join(f"{k}={v}" for k, v in r.items()))
    return 0


def cmd_ons(args, settings) -> int:
    o = settings.sources.ons
    items = ons.search_items(session(settings.sources.user_agent), o.portal, o.orgid, " ".join(args.words))
    for i in sorted(items, key=lambda x: x["title"]):
        print(f"{i['title']}\n    {i['url']}")
    print(f"{len(items)} items")
    return 0


def cmd_config(args, settings) -> int:
    print(settings.model_dump_json(indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="evsite", description="EV charger siting for London")
    sub = p.add_subparsers(dest="command", required=True)

    p_db = sub.add_parser("db", help="database setup")
    db_sub = p_db.add_subparsers(dest="db_command", required=True)
    db_sub.add_parser("init", help="create database, extensions and schemas").set_defaults(
        func=cmd_db_init
    )
    db_sub.add_parser("info", help="show server and extension versions").set_defaults(
        func=cmd_db_info
    )

    p_in = sub.add_parser("ingest", help="download sources and load raw and ref tables")
    p_in.add_argument(
        "--only", nargs="+", choices=ingest.STEPS, help="run these steps only, in the given order"
    )
    p_in.add_argument("--refresh", action="store_true", help="download again even when cached")
    p_in.set_defaults(func=cmd_ingest)

    sub.add_parser("network", help="build the walking graph from the OSM extract").set_defaults(
        func=cmd_network
    )

    p_mo = sub.add_parser("model", help="build demand, existing chargers and candidate sites")
    p_mo.add_argument(
        "--only", nargs="+", choices=list(model.STEPS), help="run these steps only, in the given order"
    )
    p_mo.set_defaults(func=cmd_model)

    p_ons = sub.add_parser("ons", help="search ONS Open Geography layers by title words")
    p_ons.add_argument("words", nargs="+", help="search words")
    p_ons.set_defaults(func=cmd_ons)

    sub.add_parser("config", help="print resolved settings").set_defaults(func=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    load_dotenv()  # credentials from .env
    args = build_parser().parse_args(argv)
    settings = load_settings()
    return args.func(args, settings)


if __name__ == "__main__":
    sys.exit(main())
