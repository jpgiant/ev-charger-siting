import pytest

from evsite import maps


class FakeCon:
    def __init__(self, value):
        self.value = value
        self.args = None

    def execute(self, sql, args):
        self.args = args
        return self

    def fetchone(self):
        return (self.value,)


def test_pick_run_returns_latest():
    con = FakeCon(7)
    assert maps.pick_run(con, 5) == 7
    assert con.args == ("optimiser", 5)


def test_pick_run_without_runs():
    with pytest.raises(RuntimeError, match="evsite optimise"):
        maps.pick_run(FakeCon(None), 3)
