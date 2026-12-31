"""Stage 1: pull PSX daily OHLCV with psxdata and save it as one batch folder.

Examples (same in PowerShell and Command Prompt):
    python -m ingestion.ingest --mode backfill --years 20      # first run
    python -m ingestion.ingest --mode daily                     # every trading day
    python -m ingestion.ingest --mode backfill --limit 10       # quick test, 10 stocks

Output: data/raw/ingest_date=YYYY-MM-DD/prices.parquet (+ constituents, summary.json)
Jenkins then copies the folder to HDFS and S3.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date, timedelta

import pandas as pd

from ingestion.common import INDEX_SYMBOL, normalise_prices, write_batch

log = logging.getLogger("ingest")


def fetch_constituents(psx) -> pd.DataFrame:
    """KSE-100 members with their sector (sector comes from the symbols list)."""
    members = psx.indices("KSE100")
    members = members.rename(columns=str.lower)
    try:
        syms = psx.symbols().rename(columns=str.lower)
        sector_col = next((c for c in syms.columns if "sector" in c), None)
        if sector_col:
            members = members.merge(
                syms[["symbol", sector_col]].rename(columns={sector_col: "sector"}),
                on="symbol", how="left",
            )
    except Exception as exc:  # sectors are nice to have, not required
        log.warning("could not fetch sectors: %s", exc)
    if "sector" not in members.columns:
        members["sector"] = "UNKNOWN"
    members["sector"] = members["sector"].fillna("UNKNOWN")
    keep = [c for c in ["symbol", "sector", "idx_weight"] if c in members.columns]
    return members[keep]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["backfill", "daily"], default="daily")
    ap.add_argument("--years", type=int, default=20, help="history length for backfill")
    ap.add_argument("--days", type=int, default=10, help="look-back window for daily mode")
    ap.add_argument("--out", default="data/raw")
    ap.add_argument("--limit", type=int, default=0, help="only the first N stocks (testing)")
    ap.add_argument("--pause", type=float, default=0.5, help="seconds between requests (PSX rate limit)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    import psxdata  # imported here so tests do not need network access

    psx = psxdata.PSXClient()
    today = date.today()
    start = today - timedelta(days=365 * args.years if args.mode == "backfill" else args.days)

    constituents = fetch_constituents(psx)
    symbols = constituents["symbol"].tolist()
    if args.limit:
        symbols = symbols[: args.limit]
    log.info("fetching %d KSE-100 stocks from %s", len(symbols), start)

    frames, failed = [], []
    for i, sym in enumerate([INDEX_SYMBOL] + symbols, 1):
        try:
            df = psx.stocks(sym, start=start, end=today)
            if df is not None and not df.empty:
                frames.append(normalise_prices(df, sym))
            else:
                failed.append(sym)
        except Exception as exc:
            log.warning("%s failed: %s", sym, exc)
            failed.append(sym)
        if i % 10 == 0:
            log.info("%d / %d done", i, len(symbols) + 1)
        time.sleep(args.pause)

    if not frames:
        log.error("no data fetched at all; is dps.psx.com.pk reachable?")
        return 1
    prices = pd.concat(frames, ignore_index=True)
    if INDEX_SYMBOL in failed:
        log.warning("KSE100 index history not available from psxdata; "
                    "run ingestion.kaggle_backfill once for the index history")
    summary = {
        "batch": today.isoformat(), "mode": args.mode, "rows": len(prices),
        "symbols": int(prices["symbol"].nunique()), "failed": failed,
        "first_date": prices["date"].min(), "last_date": prices["date"].max(),
    }
    folder = write_batch(args.out, today.isoformat(), prices, constituents, summary)
    log.info("wrote %s rows to %s (%d failed)", len(prices), folder, len(failed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
