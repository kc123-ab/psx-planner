"""The three investment strategies, in plain Python.

The same functions are used by the PySpark backtest job (processing/backtest.py)
and by the API (app/main.py), so the numbers on the page and in the report match.

All strategies work on *monthly* prices: prices[t] is the KSE-100 level at the
start of month t. Money that is not invested yet stays in cash at 0% return
(a simplification that keeps the comparison easy to explain).
"""
from __future__ import annotations

from dataclasses import dataclass

RISK_BUCKETS = ("low", "medium", "high")

# How much of the normal monthly instalment the risk-aware plan invests,
# depending on next month's forecast risk. Rows: the investor's risk level.
RISK_WEIGHTS: dict[str, dict[str, float]] = {
    "low": {"low": 1.25, "medium": 1.0, "high": 0.75},
    "medium": {"low": 1.5, "medium": 1.0, "high": 0.5},
    "high": {"low": 2.0, "medium": 1.0, "high": 0.5},
}


@dataclass
class StrategyResult:
    name: str
    values: list[float]  # portfolio value (cash + shares) at each month
    invested: list[float]  # cumulative money put into the market

    @property
    def final_value(self) -> float:
        return self.values[-1]

    @property
    def max_drawdown(self) -> float:
        """Worst fall from a previous peak, as a negative fraction (e.g. -0.18)."""
        peak, worst = self.values[0], 0.0
        for v in self.values:
            peak = max(peak, v)
            if peak > 0:
                worst = min(worst, v / peak - 1.0)
        return worst

    def summary(self, amount: float) -> dict:
        return {
            "name": self.name,
            "final_value": round(self.final_value, 2),
            "total_return": round(self.final_value / amount - 1.0, 6),
            "max_drawdown": round(self.max_drawdown, 6),
        }


def _check(prices: list[float], amount: float) -> None:
    if len(prices) < 2:
        raise ValueError("need at least 2 monthly prices (start and end)")
    if amount <= 0:
        raise ValueError("amount must be positive")
    if any(p <= 0 for p in prices):
        raise ValueError("prices must be positive")


def lump_sum(prices: list[float], amount: float) -> StrategyResult:
    """Invest everything at the start of month 0 and hold."""
    _check(prices, amount)
    units = amount / prices[0]
    return StrategyResult(
        "Lump sum", [units * p for p in prices], [amount] * len(prices)
    )


def _run_instalments(prices, amount, plan) -> tuple[list[float], list[float]]:
    """Shared engine: plan(t, cash_left, months_left) -> rupees to invest at t."""
    months = len(prices) - 1  # number of buying months (t = 0 .. months-1)
    cash, units, put_in = amount, 0.0, 0.0
    values, invested = [], []
    for t, price in enumerate(prices):
        if t < months:
            months_left = months - t
            buy = cash if months_left == 1 else min(cash, plan(t, cash, months_left))
            units += buy / price
            cash -= buy
            put_in += buy
        values.append(units * price + cash)
        invested.append(put_in)
    return values, invested


def monthly(prices: list[float], amount: float) -> StrategyResult:
    """Rupee-cost averaging: the same amount every month."""
    _check(prices, amount)
    values, invested = _run_instalments(
        prices, amount, lambda t, cash, left: cash / left
    )
    return StrategyResult("Monthly instalments", values, invested)


def risk_aware(
    prices: list[float], amount: float, risk_forecasts: list[str], risk_level: str
) -> StrategyResult:
    """Invest more of the monthly budget when next month's forecast risk is low.

    risk_forecasts[t] is the model's forecast bucket for month t (made at the
    start of month t, before the price moves).
    """
    _check(prices, amount)
    weights = RISK_WEIGHTS[risk_level]
    if len(risk_forecasts) < len(prices) - 1:
        raise ValueError("need one risk forecast per buying month")

    def plan(t, cash, left):
        return weights.get(risk_forecasts[t], 1.0) * cash / left

    values, invested = _run_instalments(prices, amount, plan)
    return StrategyResult("Risk-aware", values, invested)


def run_all(
    prices: list[float], amount: float, risk_forecasts: list[str], risk_level: str
) -> list[StrategyResult]:
    return [
        lump_sum(prices, amount),
        monthly(prices, amount),
        risk_aware(prices, amount, risk_forecasts, risk_level),
    ]


def suggested_split(amount: float, months: int, next_risk: str, risk_level: str) -> dict:
    """What the risk-aware plan would put in the market next month."""
    base = amount / months
    invest = min(amount, RISK_WEIGHTS[risk_level].get(next_risk, 1.0) * base)
    return {
        "next_month_risk": next_risk,
        "base_instalment": round(base, 2),
        "invest_next_month": round(invest, 2),
        "keep_in_cash": round(amount - invest, 2),
    }
