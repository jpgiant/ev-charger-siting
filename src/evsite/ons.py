"""ONS Open Geography Portal (ArcGIS FeatureServer) access."""

from __future__ import annotations

import json
import re

import geopandas as gpd
import pandas as pd
import requests

from evsite.http import get_json

PAGE = 1000  # smaller pages keep full-resolution layers under the server time limit


def _rank(title: str) -> tuple[int, int, str]:
    """Sort key: latest year in the title, then version number."""
    years = [int(y) for y in re.findall(r"20\d\d", title)]
    versions = [int(v) for v in re.findall(r"\bV(\d+)\b", title)]
    return (max(years, default=0), max(versions, default=0), title)


def search_items(s: requests.Session, portal: str, orgid: str, words: str) -> list[dict]:
    """Public feature services of an ArcGIS Online organisation matching free-text words."""
    items, start = [], 1
    while start > 0 and start <= 400:
        d = get_json(
            s,
            portal,
            {
                "q": f'{words} orgid:{orgid} type:"Feature Service"',
                "num": 100,
                "start": start,
                "f": "json",
            },
        )
        items += [{"title": r["title"], "url": r["url"]} for r in d.get("results", []) if r.get("url")]
        start = d.get("nextStart", -1)
    return items


def pick_item(items: list[dict], title_pattern: str) -> dict:
    """Latest item whose title matches the pattern (by year, then version)."""
    rx = re.compile(title_pattern, re.IGNORECASE)
    hits = [i for i in items if rx.search(i["title"])]
    if not hits:
        titles = sorted({i["title"] for i in items})[:25]
        raise LookupError(f"no ONS item title matches {title_pattern!r}; found: {titles}")
    return max(hits, key=lambda i: _rank(i["title"]))


def layer_url(url: str) -> str:
    """Layer endpoint: a bare FeatureServer URL gets layer 0."""
    url = url.rstrip("/")
    return url if re.search(r"/\d+$", url) else url + "/0"


def field(fields: list[str], pattern: str) -> str:
    """Single field name matching pattern, case-insensitive."""
    rx = re.compile(pattern, re.IGNORECASE)
    hits = [f for f in fields if rx.fullmatch(f)]
    if len(hits) != 1:
        raise LookupError(f"expected one field matching {pattern!r}, got {hits} from {fields}")
    return hits[0]


def layer_fields(s: requests.Session, layer_url: str) -> list[str]:
    return [f["name"] for f in get_json(s, layer_url, {"f": "json"})["fields"]]


def query(
    s: requests.Session,
    layer_url: str,
    where: str = "1=1",
    bbox: tuple[float, float, float, float] | None = None,
    out_fields: str = "*",
) -> gpd.GeoDataFrame:
    """All features of a layer as WGS84, paged; bbox is lon/lat."""
    params = {
        "where": where,
        "outFields": out_fields,
        "outSR": 4326,
        "f": "geojson",
        "resultRecordCount": PAGE,
    }
    if bbox:
        params |= {
            "geometry": json.dumps(
                {"xmin": bbox[0], "ymin": bbox[1], "xmax": bbox[2], "ymax": bbox[3]}
            ),
            "geometryType": "esriGeometryEnvelope",
            "inSR": 4326,
            "spatialRel": "esriSpatialRelIntersects",
        }
    # page through results; the server caps each response
    parts, offset = [], 0
    while True:
        d = get_json(s, f"{layer_url}/query", params | {"resultOffset": offset})
        if "error" in d:
            raise RuntimeError(f"ArcGIS error from {layer_url}: {d['error']}")
        feats = d.get("features", [])
        if feats:
            parts.append(gpd.GeoDataFrame.from_features(feats, crs=4326))
        if len(feats) < PAGE and not d.get("properties", {}).get("exceededTransferLimit"):
            break
        offset += len(feats)
        if not feats:
            break
    if not parts:
        return gpd.GeoDataFrame(geometry=[], crs=4326)
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=4326)
