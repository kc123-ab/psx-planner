"""Collect everything the app needs into app/artifacts/ before `docker build`.

    python scripts/assemble_artifacts.py --model models/current --raw data/raw
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

COPY = ["metrics.json", "risk.json", "index_monthly.json"]


def market_snapshot(raw: Path) -> dict:
    files = sorted(raw.glob("ingest_date=*/prices.parquet"))
    if not files:
        return {}
    df = pd.concat([pd.read_parquet(f, filters=[("symbol", "==", "KSE100")]) for f in files])
    df = df.drop_duplicates("date", keep="last").sort_values("date")
    if len(df) < 2:
        return {}
    last, prev = df.iloc[-1], df.iloc[-2]
    return {"symbol": "KSE100", "last": round(float(last.close), 2),
            "change": round(float(last.close - prev.close), 2),
            "change_pct": round(float(last.close / prev.close - 1), 6),
            "date": str(pd.Timestamp(last.date).date())}


def latest_ingest(raw: Path) -> dict:
    sums = sorted(raw.glob("ingest_date=*/summary.json"), key=os.path.getmtime)
    return json.loads(sums[-1].read_text()) if sums else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="models/current")
    ap.add_argument("--backtest", default="build/backtest_summary.json")
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--stats", default="data/features_stats.json")
    ap.add_argument("--gate", default="build/model/gate.json")
    ap.add_argument("--out", default="app/artifacts")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in COPY:
        shutil.copy(Path(a.model, name), out / name)
    shutil.copy(a.backtest, out / "backtest_summary.json")
    (out / "market.json").write_text(json.dumps(market_snapshot(Path(a.raw)), indent=2))
    stats = json.loads(Path(a.stats).read_text()) if Path(a.stats).exists() else {}
    gate = json.loads(Path(a.gate).read_text()) if Path(a.gate).exists() else {}
    ingest = latest_ingest(Path(a.raw))
    pipeline = {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "build_number": os.environ.get("BUILD_NUMBER", "local"),
        "git_commit": os.environ.get("GIT_COMMIT", "")[:7],
        "last_ingestion": ingest.get("batch"), "ingestion_rows": ingest.get("rows"),
        "synthetic_data": bool(ingest.get("synthetic")),
        "rows_processed": stats.get("rows_in"), "spark_seconds": stats.get("seconds"),
        "spark_master": stats.get("master"), "gate_decision": gate.get("decision"),
    }
    (out / "pipeline.json").write_text(json.dumps(pipeline, indent=2))
    print(f"artifacts ready in {out}: {sorted(p.name for p in out.iterdir())}")


if __name__ == "__main__":
    main()
