import pytest
from pydantic import ValidationError

from evsite.config import Access, load_dotenv, load_settings


def test_settings_load():
    s = load_settings()
    assert s.area.crs == 27700
    assert s.access.minutes == 5
    assert s.optimise.n_sites == 100


def test_limits_headline_first():
    a = Access(walk_speed_mps=1.33, minutes=5, sensitivity=[3, 5, 10])
    assert a.limits == [5, 3, 10]
    assert a.seconds() == 300
    assert a.seconds(10) == 600


@pytest.mark.parametrize("field,value", [("walk_speed_mps", 9.0), ("minutes", 0)])
def test_access_bounds(field, value):
    kw = {"walk_speed_mps": 1.33, "minutes": 5, field: value}
    with pytest.raises(ValidationError):
        Access(**kw)


def test_dotenv_does_not_overwrite(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# note\nEVS_A=from_file\nEVS_B='quoted'\nEVS_EMPTY=\n", encoding="utf-8")
    monkeypatch.setenv("EVS_A", "already_set")
    monkeypatch.delenv("EVS_B", raising=False)
    monkeypatch.delenv("EVS_EMPTY", raising=False)
    load_dotenv(env)
    import os

    assert os.environ["EVS_A"] == "already_set"
    assert os.environ["EVS_B"] == "quoted"
    assert "EVS_EMPTY" not in os.environ
