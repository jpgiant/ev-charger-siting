from evsite import model
from evsite.config import SQL_DIR, load_settings


def test_step_files_exist():
    for name in model.STEPS.values():
        assert (SQL_DIR / name).is_file(), name


def test_params_from_settings():
    p = model.params(load_settings())
    assert float(p["max_kw"]) == 22
    assert "street" in p["kinds"].split(",")
    assert set(p) == {
        "max_kw",
        "dedupe_m",
        "snap_max_m",
        "spacing_m",
        "kinds",
        "street_highways",
        "car_park_min_m2",
        "car_park_min_capacity",
    }


def test_sql_reads_only_known_params():
    import re

    keys = set(model.params(load_settings()))
    for name in model.STEPS.values():
        used = set(re.findall(r"k = '(\w+)'", (SQL_DIR / name).read_text(encoding="utf-8")))
        assert used <= keys, (name, used - keys)
