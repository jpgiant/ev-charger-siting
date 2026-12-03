"""Census and DfT table parsing."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pandas as pd

QUARTER = re.compile(r"^(\d{4}) Q([1-4])$")


def snake(name: str, limit: int = 63) -> str:
    """Postgres-safe column name."""
    s = re.sub(r"[^0-9a-zA-Z]+", "_", name.strip()).strip("_").lower()
    if s and s[0].isdigit():
        s = "c_" + s
    return s[:limit]


def census_oa(zip_path: Path) -> pd.DataFrame:
    """Output Area CSV from a Nomis bulk zip, with snake_case columns."""
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if re.search(r"-oa\.csv$", n, re.IGNORECASE)]
        if len(names) != 1:
            raise LookupError(f"expected one *-oa.csv in {zip_path.name}, got {names}")
        with z.open(names[0]) as f:
            df = pd.read_csv(f)
    cols = [snake(c) for c in df.columns]
    if len(set(cols)) != len(cols):
        raise ValueError(f"column names collide after shortening in {names[0]}")
    df.columns = cols
    if "geography_code" not in df.columns:
        raise LookupError(f"no 'geography code' column in {names[0]}: {list(df.columns)[:5]}")
    return df.rename(columns={"geography_code": "oa21cd"})


def quarter_key(label: str) -> int:
    m = QUARTER.match(label.strip())
    if not m:
        raise ValueError(f"not a quarter label: {label!r}")
    return int(m.group(1)) * 10 + int(m.group(2))


def veh_long(df: pd.DataFrame, lsoas: set[str], from_quarter: str) -> pd.DataFrame:
    """Wide DfT LSOA table to long rows (lsoa21cd, fuel, keepership, quarter, vehicles)."""
    df = df.rename(columns={c: c.strip() for c in df.columns})
    missing = {"LSOA21CD", "Fuel", "Keepership"} - set(df.columns)
    if missing:
        raise LookupError(f"DfT table lacks columns {sorted(missing)}")
    # quarter columns such as "2025 Q2", from the start quarter on
    start = quarter_key(from_quarter)
    qcols = [c for c in df.columns if QUARTER.match(c) and quarter_key(c) >= start]
    df = df[df["LSOA21CD"].isin(lsoas)]
    long = df.melt(
        id_vars=["LSOA21CD", "Fuel", "Keepership"],
        value_vars=qcols,
        var_name="quarter",
        value_name="vehicles",
    )
    # suppressed cells ("[c]", "[x]") become null
    long["vehicles"] = pd.to_numeric(long["vehicles"], errors="coerce")
    long.columns = ["lsoa21cd", "fuel", "keepership", "quarter", "vehicles"]
    return long


def find_asset_url(page_text: str, table: str) -> str:
    """Asset CSV URL for a DfT table from the GOV.UK content API response text."""
    rx = re.compile(r"https://assets\.publishing\.service\.gov\.uk/[^\"\s]+/" + re.escape(table) + r"\.csv")
    hits = sorted(set(rx.findall(page_text)))
    if not hits:
        raise LookupError(f"no CSV link for {table} on the GOV.UK page")
    return hits[-1]
