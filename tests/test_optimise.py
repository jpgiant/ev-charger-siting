import pytest

from evsite import optimise

# toy case: site 1 is the best single site but overlaps 2 and 3
COVER = {1: {"a", "b", "c", "d"}, 2: {"a", "b", "e"}, 3: {"c", "d", "f"}, 4: {"g", "h"}, 5: {"d"}}
DEMAND = {"a": 10, "b": 10, "c": 10, "d": 10, "e": 18, "f": 18, "g": 6, "h": 5}


def test_greedy_takes_biggest_first():
    g = optimise.greedy(COVER, DEMAND, 2)
    assert g[0] == 1 and optimise.value(g, COVER, DEMAND) == 58


def test_rank_gains_sum_to_value():
    r = optimise.rank([2, 3], COVER, DEMAND)
    assert sum(g for _, g in r) == optimise.value([2, 3], COVER, DEMAND) == 76


def test_dedupe_keeps_lowest_id():
    d = optimise.dedupe({7: {"a"}, 3: {"a"}, 4: {"b"}})
    assert sorted(d) == [3, 4]


@pytest.fixture
def slv():
    try:
        return optimise.solver("CBC", 30, 0)
    except RuntimeError:
        pytest.skip("no CBC solver installed")


def test_mclp_beats_greedy(slv):
    chosen, obj, status = optimise.mclp(COVER, DEMAND, 2, slv)
    assert status == "Optimal" and sorted(chosen) == [2, 3] and obj == 76


def test_lp_bound_not_below_mip(slv):
    _, bound, _ = optimise.mclp(COVER, DEMAND, 2, slv, relax=True)
    assert bound >= 76 - 1e-6


def test_unknown_limit_rejected():
    from evsite.config import load_settings

    with pytest.raises(RuntimeError):
        optimise.run(load_settings(), minutes=7)
