from evsite import access
from evsite.config import load_settings


def test_access_params():
    p = access.access_params(load_settings())
    assert float(p["headline_s"]) == 300
    assert float(p["max_s"]) == 600  # longest of 3, 5 and 10 minutes


def test_batches():
    rows = list(range(1203))
    sizes = [len(b) for b in access.batches(rows, 500)]
    assert sizes == [500, 500, 203]


def test_edges_sql_envelope():
    sql = access.edges_sql([100.0, 300.0], [50.0, 80.0], 900)
    assert "ST_MakeEnvelope(-800, -850, 1200, 980, 27700)" in sql
