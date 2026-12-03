"""Open Charge Map API."""

from __future__ import annotations

import json

import geopandas as gpd
import pandas as pd
import requests

from evsite.http import get_json


def fetch(
    s: requests.Session, api: str, key: str, bbox: tuple[float, float, float, float]
) -> list[dict]:
    """POIs inside a lon/lat bbox, compact form."""
    w, south, e, n = bbox
    params = {
        "output": "json",
        "countrycode": "GB",
        "boundingbox": f"({south},{w}),({n},{e})",
        "maxresults": 20000,
        "compact": "true",
        "verbose": "false",
        "key": key,
    }
    return get_json(s, api, params)


def to_frame(pois: list[dict]) -> gpd.GeoDataFrame:
    rows = []
    for p in pois:
        a = p.get("AddressInfo") or {}
        if a.get("Latitude") is None or a.get("Longitude") is None:
            continue
        rows.append(
            {
                "ocm_id": p.get("ID"),
                "uuid": p.get("UUID"),
                "title": a.get("Title"),
                "operator_id": p.get("OperatorID"),
                "usage_type_id": p.get("UsageTypeID"),
                "status_type_id": p.get("StatusTypeID"),
                "data_provider_id": p.get("DataProviderID"),
                "number_of_points": p.get("NumberOfPoints"),
                "date_last_verified": p.get("DateLastVerified"),
                "connections": json.dumps(p.get("Connections") or []),
                "lon": a["Longitude"],
                "lat": a["Latitude"],
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return gpd.GeoDataFrame(df, geometry=[], crs=4326)
    g = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.lon, df.lat), crs=4326)
    return g.drop(columns=["lon", "lat"])
