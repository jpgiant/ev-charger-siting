"""Pipeline settings."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from pydantic import BaseModel, field_validator

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
SQL_DIR = ROOT / "sql"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"


class Db(BaseModel):
    host: str = "localhost"
    port: int = 5432
    user: str = "postgres"
    database: str = "evsite"


class Area(BaseModel):
    name: str
    crs: int
    pilot_borough: str
    lad_prefix: str = "E09"
    buffer_m: float = 1000


class OnsLayer(BaseModel):
    query: str
    title: str
    url: str = ""  # fixed FeatureServer URL; skips the search


class Ons(BaseModel):
    portal: str
    orgid: str
    layers: dict[str, OnsLayer]


class Sources(BaseModel):
    ons: Ons
    nomis_base: str
    census_tables: list[str]
    dft_page: str
    dft_table: str
    dft_from: str
    osm_pbf: str
    ocm_api: str
    user_agent: str = "evsite/0.1"


class Access(BaseModel):
    walk_speed_mps: float
    minutes: int
    sensitivity: list[int] = []
    snap_max_m: float = 100

    @field_validator("walk_speed_mps")
    @classmethod
    def _speed(cls, v):
        if not 0.5 <= v <= 2.5:
            raise ValueError(f"walk_speed_mps out of range 0.5-2.5: {v}")
        return v

    @field_validator("minutes")
    @classmethod
    def _minutes(cls, v):
        if not 1 <= v <= 30:
            raise ValueError(f"minutes out of range 1-30: {v}")
        return v

    @property
    def limits(self) -> list[int]:
        """Headline limit first, then sensitivity limits, no duplicates."""
        return list(dict.fromkeys([self.minutes, *self.sensitivity]))

    def seconds(self, minutes: int | None = None) -> float:
        return 60.0 * (minutes if minutes is not None else self.minutes)


class Chargers(BaseModel):
    dedupe_m: float
    max_kw: float


class Candidates(BaseModel):
    street_spacing_m: float
    street_highways: list[str] = ["residential", "living_street", "unclassified"]
    kinds: list[str]
    car_park_min_m2: float = 500
    car_park_min_capacity: int = 20


class Optimise(BaseModel):
    n_sites: int
    solver: str = "CBC"
    time_limit_s: float = 600
    gap_rel: float = 0.001


class R2(BaseModel):
    bucket: str
    prefix: str
    public_url: str


class Site(BaseModel):
    url: str


class Network(BaseModel):
    highways: list[str]
    foot_no: list[str] = ["no", "use_sidepath"]
    access_no: list[str] = ["no", "private"]
    foot_ok: list[str] = ["yes", "designated", "permissive"]


class Settings(BaseModel):
    db: Db
    area: Area
    sources: Sources
    access: Access
    network: Network
    chargers: Chargers
    candidates: Candidates
    optimise: Optimise
    r2: R2
    site: Site


def load_settings(path: Path | None = None) -> Settings:
    with open(path or CONFIG_DIR / "settings.toml", "rb") as f:
        return Settings.model_validate(tomllib.load(f))


def load_dotenv(path: Path | None = None) -> None:
    """Read KEY=VALUE lines from .env into os.environ without overwriting set values."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)
