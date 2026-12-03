import json
import zipfile

import pandas as pd
import pytest

from evsite import ingest, ocm, ons, osm, tables

ITEMS = [
    {"title": t, "url": f"https://example.test/{i}/FeatureServer"}
    for i, t in enumerate(
        [
            "Output Areas (December 2021) Boundaries EW BGC (V2)",
            "Output Areas (December 2021) Boundaries EW BFE (V9)",
            "Output Areas (December 2021) EW Population Weighted Centroids (V3)",
            "Output Areas (December 2021) EW Population Weighted Centroids (V4)",
            "Output Areas (December 2021) Boundaries EW BGC (V2) and Rural Urban Classification",
            "Lower layer Super Output Areas (December 2021) Boundaries EW BFE (V9)",
            "Lower layer Super Output Areas (December 2021) Boundaries EW BFE (V10) and Rural Urban Classification",
            "2021 Output Area (Population Weighted Centroid)",
            "Lower layer Super Output Areas (December 2021) EW Population Weighted Centroids",
            "Local Authority Districts (May 2024) Boundaries UK BGC",
            "Local Authority Districts (May 2026) Boundaries UK BGC",
            "Local Authority Districts (May 2026) Boundaries UK BFC",
        ]
    )
]


def test_settings_titles_pick_latest():
    from evsite.config import load_settings

    layers = load_settings().sources.ons.layers
    title = {k: ons.pick_item(ITEMS, layers[k].title)["title"] for k in layers}
    assert title["oa"].startswith("Output Areas (December 2021) Boundaries EW BGC (V2)")
    assert "BFE (V10)" in title["lsoa"]
    assert title["pwc"] == "2021 Output Area (Population Weighted Centroid)"
    assert title["lad"] == "Local Authority Districts (May 2026) Boundaries UK BGC"


def test_layer_url():
    fs = "https://example.test/arcgis/rest/services/X/FeatureServer"
    assert ons.layer_url(fs) == fs + "/0"
    assert ons.layer_url(fs + "/3/") == fs + "/3"


def test_settings_urls_are_layers():
    from evsite.config import load_settings

    for k, layer in load_settings().sources.ons.layers.items():
        if layer.url:
            assert ons.layer_url(layer.url) == layer.url, k


def test_pick_item_missing():
    with pytest.raises(LookupError):
        ons.pick_item(ITEMS, "^Wards")


def test_search_items_paging():
    class Fake:
        def __init__(self):
            self.calls = []

        def get(self, url, params=None, timeout=None):
            self.calls.append(params["start"])
            page = {1: (["A", "B"], 3), 3: (["C"], -1)}[params["start"]]
            body = {
                "results": [{"title": t, "url": f"u/{t}"} for t in page[0]],
                "nextStart": page[1],
            }

            class R:
                status_code = 200

                def raise_for_status(self):
                    pass

                def json(self):
                    return body

            return R()

    f = Fake()
    items = ons.search_items(f, "portal", "org", "words")
    assert [i["title"] for i in items] == ["A", "B", "C"] and f.calls == [1, 3]


def test_field_match():
    assert ons.field(["FID", "LAD24CD", "LAD24NM", "LAD24NMW"], r"LAD\d{2}NM") == "LAD24NM"
    with pytest.raises(LookupError):
        ons.field(["FID"], r"OA21CD")


def test_parse_hstore():
    t = '"amenity"=>"charging_station","socket:type2"=>"4","name"=>"Bay \\"A\\""'
    assert osm.parse_hstore(t) == {
        "amenity": "charging_station",
        "socket:type2": "4",
        "name": 'Bay "A"',
    }
    assert osm.parse_hstore(None) == {}
    assert osm.parse_hstore(float("nan")) == {}


def test_snake():
    assert tables.snake("Number of cars or vans: Total: All households") == (
        "number_of_cars_or_vans_total_all_households"
    )
    assert tables.snake("2021 Q1") == "c_2021_q1"
    assert len(tables.snake("x" * 100)) == 63


def test_census_oa(tmp_path):
    csv = "date,geography,geography code,Number of cars or vans: Total: All households\n"
    csv += "2021,E00000001,E00000001,120\n"
    path = tmp_path / "census2021-ts045.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("census2021-ts045-oa.csv", csv)
        z.writestr("census2021-ts045-lsoa.csv", csv)
    df = tables.census_oa(path)
    assert list(df.columns)[:3] == ["date", "geography", "oa21cd"]
    assert df.iloc[0, -1] == 120


def test_veh_long():
    wide = pd.DataFrame(
        {
            "LSOA21CD": ["E01000001", "E01000002", "E01099999"],
            "LSOA21NM": ["a", "b", "c"],
            "Fuel": ["Total"] * 3,
            "Keepership": ["Private"] * 3,
            "2018 Q4": ["1", "1", "1"],
            "2019 Q1": ["5", "[c]", "7"],
            "2025 Q2": ["9", "3", "8"],
        }
    )
    long = tables.veh_long(wide, {"E01000001", "E01000002"}, "2019 Q1")
    assert set(long["quarter"]) == {"2019 Q1", "2025 Q2"}
    assert len(long) == 4
    assert long["vehicles"].isna().sum() == 1


def test_find_asset_url():
    page = json.dumps(
        {
            "details": {
                "attachments": [
                    {"url": "https://assets.publishing.service.gov.uk/media/abc/df_VEH0145.csv"},
                    {"url": "https://assets.publishing.service.gov.uk/media/def/df_VEH0135.csv"},
                ]
            }
        }
    )
    assert tables.find_asset_url(page, "df_VEH0145").endswith("/abc/df_VEH0145.csv")
    with pytest.raises(LookupError):
        tables.find_asset_url(page, "df_VEH9999")


def test_ocm_frame():
    pois = [
        {"ID": 1, "AddressInfo": {"Title": "A", "Latitude": 51.5, "Longitude": -0.1},
         "Connections": [{"PowerKW": 7}], "NumberOfPoints": 2},
        {"ID": 2, "AddressInfo": {"Title": "no coords"}},
    ]
    g = ocm.to_frame(pois)
    assert len(g) == 1 and g.crs.to_epsg() == 4326
    assert json.loads(g.iloc[0]["connections"]) == [{"PowerKW": 7}]


OSM_XML = """<?xml version='1.0' encoding='UTF-8'?>
<osm version='0.6'>
  <node id='1' lat='51.53' lon='-0.10'><tag k='amenity' v='charging_station'/><tag k='socket:type2' v='2'/></node>
  <node id='2' lat='51.531' lon='-0.101'><tag k='amenity' v='bench'/></node>
  <node id='3' lat='51.532' lon='-0.102'/>
  <node id='4' lat='51.532' lon='-0.100'/>
  <node id='5' lat='51.534' lon='-0.100'/>
  <node id='6' lat='51.534' lon='-0.102'/>
  <way id='10'><nd ref='3'/><nd ref='4'/><nd ref='5'/><nd ref='6'/><nd ref='3'/>
    <tag k='amenity' v='parking'/><tag k='name' v='Car park'/></way>
</osm>
"""


def test_osm_select(tmp_path):
    path = tmp_path / "tiny.osm"
    path.write_text(OSM_XML, encoding="utf-8")
    ch = osm.chargers(path)
    assert list(ch["osm_id"]) == [1]
    assert ch.iloc[0]["tags"]["socket:type2"] == "2"
    pois = osm.pois(path)
    park = pois[pois["kind"] == "car_park"]
    assert len(park) == 1 and park.iloc[0]["osm_type"] == "way"
    assert park.iloc[0]["area_m2"] > 1000


def test_borough_from_lsoa_name():
    lad = pd.DataFrame({"code": ["E09000007", "E09000021"], "name": ["Camden", "Kingston upon Thames"]})
    names = pd.Series(["Camden 001A", "Kingston upon Thames 023D", "Elmbridge 001A"])
    out = ingest.borough_from_lsoa_name(names, lad)
    assert out.tolist()[:2] == ["E09000007", "E09000021"]
    assert pd.isna(out.iloc[2])


def test_get_json_retries(monkeypatch):
    from evsite import http

    class R:
        def __init__(self, code):
            self.status_code, self.url = code, "u"

        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True}

    codes = iter([504, 502, 200])

    class S:
        def get(self, url, params=None, timeout=None):
            return R(next(codes))

    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    assert http.get_json(S(), "u") == {"ok": True}
