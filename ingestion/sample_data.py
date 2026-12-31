"""Generate SYNTHETIC price data for tests and offline development.

This is NOT real PSX data. It only has the same shape (symbols, dates, OHLCV)
so the pipeline can be tested without network access. Volatility follows a
GARCH(1,1) process, so it clusters like real markets and the model has
something to learn.

    python -m ingestion.sample_data --symbols 30 --years 10
"""
from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

from ingestion.common import INDEX_SYMBOL, write_batch

SECTORS = ["BANKS", "CEMENT", "FERTILIZER", "OIL & GAS", "POWER", "TECH"]


def generate(n_symbols: int = 30, years: int = 10, seed: int = 7) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(end=pd.Timestamp("2026-12-15"), periods=years * 245)
    n = len(dates)
    # market factor with GARCH(1,1) volatility
    omega, alpha, beta = 2e-6, 0.09, 0.89
    var = np.empty(n)
    mkt = np.empty(n)
    var[0] = omega / (1 - alpha - beta)
    for t in range(n):
        if t:
            var[t] = omega + alpha * mkt[t - 1] ** 2 + beta * var[t - 1]
        mkt[t] = 0.0004 + np.sqrt(var[t]) * rng.standard_normal()
    frames, members = [], []
    for i in range(n_symbols):
        sym = f"SYN{i:03d}"
        beta_i = rng.uniform(0.6, 1.4)
        idio = rng.uniform(0.008, 0.02) * rng.standard_normal(n)
        r = beta_i * mkt + idio
        close = 100 * np.exp(np.cumsum(r))
        frames.append(_ohlcv(sym, dates, close, rng))
        members.append({"symbol": sym, "sector": SECTORS[i % len(SECTORS)],
                        "idx_weight": round(100 / n_symbols, 4)})
    index_close = 40000 * np.exp(np.cumsum(mkt))
    frames.append(_ohlcv(INDEX_SYMBOL, dates, index_close, rng))
    return pd.concat(frames, ignore_index=True), pd.DataFrame(members)


def _ohlcv(sym, dates, close, rng):
    spread = np.abs(rng.normal(0, 0.006, len(close)))
    open_ = close * (1 + rng.normal(0, 0.003, len(close)))
    return pd.DataFrame({
        "symbol": sym, "date": dates, "open": open_,
        "high": np.maximum(open_, close) * (1 + spread),
        "low": np.minimum(open_, close) * (1 - spread),
        "close": close, "volume": rng.integers(1e4, 5e6, len(close)).astype(float),
    })


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", type=int, default=30)
    ap.add_argument("--years", type=int, default=10)
    ap.add_argument("--out", default="data/raw")
    args = ap.parse_args(argv)
    prices, members = generate(args.symbols, args.years)
    summary = {"batch": "synthetic", "rows": len(prices), "synthetic": True,
               "symbols": int(prices["symbol"].nunique())}
    folder = write_batch(args.out, "synthetic", prices, members, summary)
    print(f"wrote {len(prices)} SYNTHETIC rows to {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
