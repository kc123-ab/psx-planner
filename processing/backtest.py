"""Stage 6: PySpark backtest of the three strategies over every historical window.

For every start month, horizon (1-36 months) and investor risk level, run lump
sum, monthly instalments and the risk-aware plan on the KSE-100, using the
promoted model's walk-forward risk forecasts. Spark spreads the ~7,000+
simulations across executors; results are then summarised per horizon/risk.

    python -m processing.backtest --model models/current --out build/backtest_summary.json
    spark-submit --master yarn --py-files planner.zip processing/backtest.py --model ... --out ...
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planner.strategies import RISK_WEIGHTS, run_all  # noqa: E402

MAX_HORIZON = 36
NAMES = ("Lump sum", "Monthly instalments", "Risk-aware")


def simulate(task, closes, risks):
    start, horizon, level = task
    prices = closes[start:start + horizon + 1]
    results = run_all(prices, 1.0, risks[start:start + horizon], level)
    return [((horizon, level), (r.name, r.final_value, r.max_drawdown)) for r in results] + \
        [((horizon, level), ("_winner", max(results, key=lambda r: r.final_value).name, 0.0))]


def summarise(rows) -> dict:
    finals = {n: [] for n in NAMES}
    dds = {n: [] for n in NAMES}
    wins = {n: 0 for n in NAMES}
    for name, value, dd in rows:
        if name == "_winner":
            wins[value] += 1
        else:
            finals[name].append(value)
            dds[name].append(dd)
    n = max(len(finals[NAMES[0]]), 1)
    return {"windows": len(finals[NAMES[0]]), "strategies": [
        {"name": k,
         "median_multiple": round(statistics.median(finals[k]), 4),
         "worst_multiple": round(min(finals[k]), 4),
         "best_multiple": round(max(finals[k]), 4),
         "median_max_drawdown": round(statistics.median(dds[k]), 4),
         "win_share": round(wins[k] / n, 4)} for k in NAMES]}


def planner_zip() -> str:
    path = os.path.join(tempfile.mkdtemp(), "planner.zip")
    with zipfile.ZipFile(path, "w") as z:
        for f in (ROOT / "planner").glob("*.py"):
            z.write(f, f"planner/{f.name}")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="models/current", help="folder with index_monthly.json")
    ap.add_argument("--out", default="build/backtest_summary.json")
    ap.add_argument("--partitions", type=int, default=8)
    args = ap.parse_args(argv)

    from pyspark import SparkConf
    from pyspark.sql import SparkSession

    conf = SparkConf()
    # spark-submit passes --master itself; a plain `python ...` run defaults to local[*]
    if os.environ.get("SPARK_MASTER"):
        conf.setMaster(os.environ["SPARK_MASTER"])
    spark = SparkSession.builder.appName("psx-backtest").config(conf=conf).getOrCreate()
    sc = spark.sparkContext
    sc.addPyFile(planner_zip())  # ship the strategy code to the executors

    monthly = json.loads(Path(args.model, "index_monthly.json").read_text())
    closes = [m["close"] for m in monthly]
    risks = [m["risk"] for m in monthly]
    b_closes, b_risks = sc.broadcast(closes), sc.broadcast(risks)

    tasks = [(s, h, lvl) for h in range(1, MAX_HORIZON + 1)
             for s in range(0, len(closes) - h) for lvl in RISK_WEIGHTS]
    t0 = time.time()
    grouped = (sc.parallelize(tasks, args.partitions)
               .flatMap(lambda t: simulate(t, b_closes.value, b_risks.value))
               .groupByKey().mapValues(summarise).collect())
    elapsed = time.time() - t0

    summary = {f"{h}|{lvl}": v for (h, lvl), v in grouped}
    out = {"simulations": len(tasks) * 3, "seconds": round(elapsed, 2),
           "first_month": monthly[0]["month"], "last_month": monthly[-1]["month"],
           "by_horizon_risk": summary}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out))
    print(f"{len(tasks) * 3} simulations in {elapsed:.1f}s on {sc.master} -> {args.out}")
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
