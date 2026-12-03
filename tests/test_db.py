import pytest

from evsite import db
from evsite.config import SQL_DIR, Db, load_dotenv, load_settings


def test_conninfo_env_override(monkeypatch):
    monkeypatch.setenv("PGPORT", "6543")
    monkeypatch.setenv("PGPASSWORD", "pw")
    monkeypatch.delenv("PGHOST", raising=False)
    info = db.conninfo(Db())
    assert info["port"] == 6543
    assert info["host"] == "localhost"
    assert info["password"] == "pw"
    assert db.conninfo(Db(), database="postgres")["dbname"] == "postgres"


def test_sqlalchemy_url(monkeypatch):
    for k in ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGPASSWORD"):
        monkeypatch.delenv(k, raising=False)
    assert db.sqlalchemy_url(Db()) == "postgresql+psycopg://postgres@localhost:5432/evsite"


def test_init_sql_creates_schemas():
    text = (SQL_DIR / "00_init.sql").read_text(encoding="utf-8")
    for name in ("raw", "ref", "net", "model", "results"):
        assert f"CREATE SCHEMA IF NOT EXISTS {name};" in text
    assert "CREATE EXTENSION IF NOT EXISTS pgrouting;" in text


@pytest.mark.db
def test_init_live():
    load_dotenv()
    info = db.init(load_settings().db)
    assert info["schemas"] == ["model", "net", "raw", "ref", "results"]
    assert info["pgrouting"]
