"""One-time backfill of KSE-100 index history from the Kaggle CSV.

Download the CSV from Kaggle (see docs/GUIDE.md), then:
    python -m ingestion.kaggle_backfill path\\to\\kse100.csv

Output: data/raw/ingest_date=kaggle/prices.parquet with symbol = KSE100.
"""
from __future__ import annotations

import argparse
import sys

import pandas as pd

from ingestion.common import INDEX_SYMBOL, normalise_prices, write_batch


def load_kaggle_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.columns = [str(c).strip().lower() for c in df.columns]
    # Kaggle files differ slightly; map the usual names.
    rename = {}
    for col in df.columns:
        if col.startswith("date"):
            rename[col] = "date"
        elif col in ("price", "close*", "adj close", "close price"):
            rename[col] = "close"
        elif col.startswith("vol"):
            rename[col] = "volume"
    df = df.rename(columns=rename)
    if "close" not in df.columns or "date" not in df.columns:
        raise ValueError(f"could not find date/close columns in {list(df.columns)}")
    for col in ("open", "high", "low"):
        if col not in df.columns:
            df[col] = df["close"]
    if "volume" in df.columns and df["volume"].dtype == object:
        # values such as "120.5M" or "980K"
        v = df["volume"].astype(str).str.replace(",", "").str.strip()
        mult = v.str[-1].map({"K": 1e3, "M": 1e6, "B": 1e9}).fillna(1.0)
        num = pd.to_numeric(v.str.rstrip("KMB"), errors="coerce")
        df["volume"] = num * mult
    return normalise_prices(df, INDEX_SYMBOL)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out", default="data/raw")
    args = ap.parse_args(argv)
    prices = load_kaggle_csv(args.csv)
    summary = {"batch": "kaggle", "rows": len(prices), "symbols": 1,
               "first_date": prices["date"].min(), "last_date": prices["date"].max()}
    folder = write_batch(args.out, "kaggle", prices, None, summary)
    print(f"wrote {len(prices)} KSE-100 rows to {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
