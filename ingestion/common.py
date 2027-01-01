"""Shared helpers for the ingestion scripts."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

PRICE_COLUMNS = ["symbol", "date", "open", "high", "low", "close", "volume"]
INDEX_SYMBOL = "KSE100"


def normalise_prices(df: pd.DataFrame, symbol: str | None = None) -> pd.DataFrame:
    """Return a frame with exactly PRICE_COLUMNS and clean types."""
    df = df.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    if symbol is not None:
        df["symbol"] = symbol
    for col in ["open", "high", "low", "close", "volume"]:
        if col not in df.columns:
            df[col] = pd.NA
        if df[col].dtype == object:
            df[col] = df[col].astype(str).str.replace(",", "", regex=False)
        # always float64: Spark cannot read batches that mix int and float columns
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
    df = df.dropna(subset=["date", "close"])
    # PSX sometimes sends the same day twice (KSE100, 2024-01-22)
    df = df.drop_duplicates(["symbol", "date"], keep="last")
    return df[PRICE_COLUMNS].sort_values(["symbol", "date"]).reset_index(drop=True)


def write_batch(out_dir: str | Path, batch: str, prices: pd.DataFrame,
                constituents: pd.DataFrame | None, summary: dict) -> Path:
    """Write one ingestion batch: <out>/ingest_date=<batch>/{prices,constituents}.parquet."""
    folder = Path(out_dir) / f"ingest_date={batch}"
    folder.mkdir(parents=True, exist_ok=True)
    prices.to_parquet(folder / "prices.parquet", index=False)
    if constituents is not None:
        constituents.to_parquet(folder / "constituents.parquet", index=False)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    return folder
