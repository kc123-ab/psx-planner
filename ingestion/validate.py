"""Stage 2: data-quality checks. Exits with code 1 (failing the Jenkins build) if
the newest batch is bad.

    python -m ingestion.validate --raw data/raw
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from ingestion.common import INDEX_SYMBOL, PRICE_COLUMNS


def check(prices: pd.DataFrame, constituents: pd.DataFrame | None,
          max_missing_share: float = 0.10) -> tuple[bool, dict]:
    problems: list[str] = []
    missing_cols = [c for c in PRICE_COLUMNS if c not in prices.columns]
    if missing_cols:
        return False, {"problems": [f"missing columns {missing_cols}"]}
    if prices.empty:
        problems.append("no rows")
    dupes = int(prices.duplicated(["symbol", "date"]).sum())
    if dupes:
        problems.append(f"{dupes} duplicate (symbol, date) rows")
    bad_price = int((prices["close"] <= 0).sum())
    if bad_price:
        problems.append(f"{bad_price} rows with close <= 0")
    bad_range = int((prices["high"] < prices["low"]).sum())
    if bad_range:
        problems.append(f"{bad_range} rows with high < low")
    missing_tickers: list[str] = []
    if constituents is not None and not constituents.empty:
        have = set(prices["symbol"])
        missing_tickers = sorted(set(constituents["symbol"]) - have)
        share = len(missing_tickers) / max(len(constituents), 1)
        if share > max_missing_share:
            problems.append(f"{len(missing_tickers)} of {len(constituents)} tickers missing")
    report = {
        "rows": int(len(prices)),
        "symbols": int(prices["symbol"].nunique()) if len(prices) else 0,
        "has_index": bool((prices["symbol"] == INDEX_SYMBOL).any()) if len(prices) else False,
        "last_date": str(prices["date"].max()) if len(prices) else None,
        "missing_tickers": missing_tickers[:20],
        "problems": problems,
    }
    return not problems, report


def latest_batch(raw: Path) -> Path:
    batches = sorted(p for p in raw.glob("ingest_date=*") if (p / "prices.parquet").exists())
    if not batches:
        raise SystemExit(f"no batches found in {raw}")
    dated = [b for b in batches if b.name[len("ingest_date="):][:1].isdigit()]
    return (dated or batches)[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--batch", help="folder to check (default: newest)")
    args = ap.parse_args(argv)
    folder = Path(args.batch) if args.batch else latest_batch(Path(args.raw))
    prices = pd.read_parquet(folder / "prices.parquet")
    cons_path = folder / "constituents.parquet"
    constituents = pd.read_parquet(cons_path) if cons_path.exists() else None
    ok, report = check(prices, constituents)
    print(f"Data quality for {folder}:")
    print(json.dumps(report, indent=2))
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
