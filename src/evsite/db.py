"""PostgreSQL connection and setup."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote

import psycopg
from psycopg import sql

from evsite.config import SQL_DIR, Db


def conninfo(db: Db, database: str | None = None) -> dict:
    """Connection keywords; PG* environment variables override settings."""
    info = {
        "host": os.environ.get("PGHOST", db.host),
        "port": int(os.environ.get("PGPORT", db.port)),
        "user": os.environ.get("PGUSER", db.user),
        "dbname": database or os.environ.get("PGDATABASE", db.database),
        "connect_timeout": int(os.environ.get("PGCONNECT_TIMEOUT", 10)),
    }
    if os.environ.get("PGPASSWORD"):
        info["password"] = os.environ["PGPASSWORD"]
    return info


def sqlalchemy_url(db: Db) -> str:
    """URL for geopandas/SQLAlchemy (psycopg 3 driver); credentials are percent-encoded."""
    i = conninfo(db)
    user = quote(i["user"], safe="")
    pw = f":{quote(i['password'], safe='')}" if "password" in i else ""
    return f"postgresql+psycopg://{user}{pw}@{i['host']}:{i['port']}/{i['dbname']}"


def engine(db: Db):
    """SQLAlchemy engine for pandas/geopandas writes."""
    from sqlalchemy import create_engine

    return create_engine(sqlalchemy_url(db))


def connect(db: Db, database: str | None = None, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(**conninfo(db, database), autocommit=autocommit)


def create_database(db: Db) -> bool:
    """Create the project database if missing. Returns True when created."""
    name = conninfo(db)["dbname"]
    with connect(db, database="postgres", autocommit=True) as con:
        exists = con.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if exists:
            return False
        con.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        return True


def run_sql_file(con: psycopg.Connection, path: Path) -> None:
    con.execute(path.read_text(encoding="utf-8"))


def init(db: Db) -> dict:
    """Create database, extensions and schemas; return server and extension versions."""
    created = create_database(db)
    # extensions and schemas are created inside the project database
    with connect(db) as con:
        run_sql_file(con, SQL_DIR / "00_init.sql")
        con.commit()
        info = versions(con)
    info["created"] = created
    return info


def versions(con: psycopg.Connection) -> dict:
    row = con.execute(
        "SELECT current_setting('server_version'), postgis_lib_version(), pgr_version()"
    ).fetchone()
    schemas = [
        r[0]
        for r in con.execute(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name IN ('raw', 'ref', 'net', 'model', 'results') ORDER BY 1"
        )
    ]
    return {
        "postgres": row[0],
        "postgis": row[1],
        "pgrouting": row[2],
        "schemas": schemas,
    }
