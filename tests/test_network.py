import numpy as np

from evsite import network

# nodes on a small grid, lon/lat; way 10 runs 1-2-3, way 11 joins at 2, way 12 is a motorway,
# way 13 is private with no foot access, way 14 is private but foot=yes
OSM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6">
  <node id="1" lat="51.5000" lon="-0.1000"/>
  <node id="2" lat="51.5000" lon="-0.0990"/>
  <node id="3" lat="51.5000" lon="-0.0980"/>
  <node id="4" lat="51.5010" lon="-0.0990"/>
  <node id="5" lat="51.5005" lon="-0.0985"/>
  <node id="6" lat="51.4990" lon="-0.0990"/>
  <node id="7" lat="51.4990" lon="-0.0980"/>
  <way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/><tag k="highway" v="residential"/></way>
  <way id="11"><nd ref="2"/><nd ref="5"/><nd ref="4"/><tag k="highway" v="footway"/></way>
  <way id="12"><nd ref="1"/><nd ref="6"/><tag k="highway" v="motorway"/></way>
  <way id="13"><nd ref="3"/><nd ref="7"/><tag k="highway" v="service"/>
    <tag k="access" v="private"/></way>
  <way id="14"><nd ref="6"/><nd ref="7"/><tag k="highway" v="service"/>
    <tag k="access" v="private"/><tag k="foot" v="yes"/></way>
</osm>
"""

HIGHWAYS = ["residential", "footway", "service"]


def _ways(tmp_path):
    path = tmp_path / "net.osm"
    path.write_text(OSM_XML, encoding="utf-8")
    return network.walk_ways(path, HIGHWAYS, ["no"], ["no", "private"], ["yes"])


def test_walk_ways_filters(tmp_path):
    assert sorted(_ways(tmp_path)["osm_id"]) == [10, 11, 14]


def test_split_ways(tmp_path):
    edges, nodes = network.split_ways(_ways(tmp_path), 27700)
    # way 10 splits at node 2; way 11 keeps its middle vertex (not shared); way 14 is one edge
    assert sorted(edges["osm_id"]) == [10, 10, 11, 14]
    assert len(nodes) == 6  # nodes 1, 2, 3, 4, 6, 7
    assert set(edges["source"]) | set(edges["target"]) == set(nodes["id"])
    w11 = edges[edges["osm_id"] == 11].iloc[0]
    assert len(w11.geometry.coords) == 3
    # the edges of way 10 meet at one shared node
    w10 = edges[edges["osm_id"] == 10]
    ends = np.r_[w10["source"], w10["target"]]
    assert sorted(np.unique(ends, return_counts=True)[1]) == [1, 1, 2]
    assert (edges["length_m"] > 50).all()
