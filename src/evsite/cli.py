"""Command line entry point."""

from __future__ import annotations

import argparse
import sys

import psycopg

from evsite import db
from evsite.config import load_dotenv, load_settings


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

    sub.add_parser("config", help="print resolved settings").set_defaults(func=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    settings = load_settings()
    return args.func(args, settings)


if __name__ == "__main__":
    sys.exit(main())
