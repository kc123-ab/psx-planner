import pytest

from planner.strategies import lump_sum, monthly, risk_aware, run_all, suggested_split


def test_lump_sum_tracks_price():
    r = lump_sum([100, 110, 121], 1000)
    assert r.values == pytest.approx([1000, 1100, 1210])
    assert r.max_drawdown == 0


def test_monthly_invests_everything_by_the_end():
    r = monthly([100, 50, 100, 100], 900)
    assert r.invested[-1] == pytest.approx(900)
    # 300 at 100 + 300 at 50 + 300 at 100 = 3 + 6 + 3 units -> 12 units * 100
    assert r.final_value == pytest.approx(1200)


def test_risk_aware_spends_more_in_low_risk_months():
    prices = [100, 100, 100, 100, 100]
    low_first = risk_aware(prices, 1000, ["low", "high", "high", "high"], "medium")
    high_first = risk_aware(prices, 1000, ["high", "low", "low", "low"], "medium")
    assert low_first.invested[0] > high_first.invested[0]
    assert low_first.invested[-1] == pytest.approx(1000)
    assert high_first.invested[-1] == pytest.approx(1000)


def test_drawdown_negative_after_fall():
    r = lump_sum([100, 80, 90], 100)
    assert r.max_drawdown == pytest.approx(-0.2)


def test_run_all_and_suggestion():
    out = run_all([100, 105, 95, 110], 1e7, ["low", "medium", "high"], "high")
    assert [r.name for r in out] == ["Lump sum", "Monthly instalments", "Risk-aware"]
    s = suggested_split(12e6, 12, "low", "medium")
    assert s["invest_next_month"] == pytest.approx(1.5e6)


def test_bad_input():
    with pytest.raises(ValueError):
        lump_sum([100], 10)
