"""Stage 3: PySpark feature job.

Reads every raw batch, removes duplicates, computes daily returns, moving
averages and rolling volatility per stock (in parallel: each symbol's window
is computed independently, so Spark spreads symbols across executors), then
keeps one row per stock per month with the target: realised volatility over
the next 21 trading days.

Local (laptop):
    python -m processing.features --raw data/raw --out data/features
On the Hadoop cluster:
    spark-submit --master yarn --deploy-mode client --num-executors 2 \
        processing/features.py --raw hdfs:///psx/raw --out hdfs:///psx/features
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

from pyspark import SparkConf
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

INDEX_SYMBOL = "KSE100"
TRADING_DAYS = 252
HORIZON = 21  # trading days in the forecast month
# PSX stops a stock from moving more than 10% (or Rs 1 for cheap stocks) in a day, so a
# bigger jump is a split, bonus issue or dividend, not trading. PSX prices are not adjusted.
MAX_DAILY_MOVE = 0.105
MAX_DAILY_RUPEES = 1.01
FEATURE_COLUMNS = [
    "vol_5", "vol_20", "vol_60", "ret_5", "ret_20", "ret_60",
    "ma_gap_5", "ma_gap_20", "ma_gap_60", "volume_change",
    "mkt_vol_20", "mkt_vol_60", "sector_id",
]


def spark_session(app: str, partitions: int | None = None) -> SparkSession:
    conf = SparkConf()
    # spark-submit passes --master itself; a plain `python ...` run defaults to local[*]
    if os.environ.get("SPARK_MASTER"):
        conf.setMaster(os.environ["SPARK_MASTER"])
    if partitions:
        conf.set("spark.sql.shuffle.partitions", str(partitions))
    conf.set("spark.sql.session.timeZone", "UTC")
    return SparkSession.builder.appName(app).config(conf=conf).getOrCreate()


def load_raw(spark: SparkSession, raw: str) -> tuple[DataFrame, DataFrame]:
    prices = (spark.read.parquet(f"{raw}/ingest_date=*/prices.parquet")
              .withColumn("batch", F.regexp_extract(F.input_file_name(), r"ingest_date=([^/]+)", 1)))
    # A newer dated batch wins over an older one, and any dated batch wins over
    # the one-off "kaggle"/"synthetic" backfills for the same (symbol, date).
    prio = F.when(F.col("batch").rlike("^[0-9]"), F.col("batch")).otherwise(F.lit("0"))
    w = Window.partitionBy("symbol", "date").orderBy(prio.desc())
    prices = (prices.withColumn("date", F.to_date("date"))
              .withColumn("_rn", F.row_number().over(w)).filter("_rn = 1")
              .drop("_rn", "batch")
              .filter((F.col("close") > 0) & F.col("date").isNotNull()))
    try:
        cons = (spark.read.parquet(f"{raw}/ingest_date=*/constituents.parquet")
                .select("symbol", "sector").dropDuplicates(["symbol"]))
    except Exception:  # no constituents yet (index-only backfill)
        cons = spark.createDataFrame([], "symbol string, sector string")
    return prices, cons


def daily_features(prices: DataFrame) -> DataFrame:
    w = Window.partitionBy("symbol").orderBy("date")
    def back(n):
        return w.rowsBetween(-(n - 1), 0)
    ann = math.sqrt(TRADING_DAYS)
    prev = F.lag("close").over(w)
    split_day = ((F.col("symbol") != INDEX_SYMBOL)
                 & (F.abs(F.col("close") / prev - 1) > MAX_DAILY_MOVE)
                 & (F.abs(F.col("close") - prev) > MAX_DAILY_RUPEES))
    df = prices.withColumn("ret", F.when(split_day, F.lit(0.0)).otherwise(F.log(F.col("close") / prev)))
    # price level rebuilt from the cleaned returns, so moving averages ignore splits too
    df = df.withColumn("adj_close", F.exp(F.coalesce(
        F.sum("ret").over(w.rowsBetween(Window.unboundedPreceding, 0)), F.lit(0.0))))
    for n in (5, 20, 60):
        df = (df.withColumn(f"vol_{n}", F.stddev("ret").over(back(n)) * ann)
                .withColumn(f"ret_{n}", F.sum("ret").over(back(n)))
                .withColumn(f"ma_gap_{n}", F.col("adj_close") / F.avg("adj_close").over(back(n)) - 1))
    df = df.withColumn(
        "volume_change",
        F.log((F.avg("volume").over(back(5)) + 1) / (F.avg("volume").over(back(60)) + 1)))
    fwd = w.rowsBetween(1, HORIZON)
    df = (df.withColumn("target_vol", F.stddev("ret").over(fwd) * ann)
            .withColumn("_fwd_n", F.count("ret").over(fwd))
            .withColumn("target_vol", F.when(F.col("_fwd_n") == HORIZON, F.col("target_vol")))
            .withColumn("_n", F.row_number().over(w))
            .drop("_fwd_n"))
    return df.filter(F.col("_n") > 60).drop("_n")  # need 60 days of history


def monthly_table(daily: DataFrame, cons: DataFrame) -> DataFrame:
    """One row per symbol per month (last trading day), plus market features."""
    daily = daily.withColumn("month", F.date_trunc("month", "date").cast("date"))
    w = Window.partitionBy("symbol", "month").orderBy(F.col("date").desc())
    monthly = daily.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")
    mkt = (monthly.filter(F.col("symbol") == INDEX_SYMBOL)
           .select("month", F.col("vol_20").alias("mkt_vol_20"), F.col("vol_60").alias("mkt_vol_60")))
    monthly = monthly.join(mkt, "month", "left").join(cons, "symbol", "left")
    monthly = monthly.withColumn(
        "sector", F.when(F.col("symbol") == INDEX_SYMBOL, "INDEX").otherwise(F.coalesce("sector", F.lit("UNKNOWN"))))
    # small, stable integer code per sector for the tree model
    monthly = monthly.withColumn("sector_id", F.abs(F.hash("sector")) % 1000)
    return monthly.select("symbol", "sector", "date", "month", "close", "volume",
                          *FEATURE_COLUMNS, "target_vol")


def scale_up(prices: DataFrame, factor: int) -> DataFrame:
    """Copy the data `factor` times with renamed symbols (for scaling experiments only)."""
    if factor <= 1:
        return prices
    copies = [prices] + [
        prices.filter(F.col("symbol") != INDEX_SYMBOL)
              .withColumn("symbol", F.concat("symbol", F.lit(f"_X{i}")))
        for i in range(1, factor)
    ]
    out = copies[0]
    for c in copies[1:]:
        out = out.unionByName(c)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--out", default="data/features")
    ap.add_argument("--partitions", type=int, default=None, help="shuffle partitions (experiment)")
    ap.add_argument("--scale-factor", type=int, default=1, help="copy data N times (experiment)")
    ap.add_argument("--stats", default="data/features_stats.json")
    args = ap.parse_args(argv)

    spark = spark_session("psx-features", args.partitions)
    t0 = time.time()
    prices, cons = load_raw(spark, args.raw)
    prices = scale_up(prices, args.scale_factor)
    if args.partitions:
        prices = prices.repartition(args.partitions, "symbol")
    prices = prices.cache()
    n_raw = prices.count()
    monthly = monthly_table(daily_features(prices), cons)
    monthly.repartition(4).write.mode("overwrite").parquet(args.out)
    n_out = spark.read.parquet(args.out).count()
    elapsed = time.time() - t0

    sc = spark.sparkContext
    stats = {
        "job": "features", "rows_in": n_raw, "rows_out": n_out,
        "seconds": round(elapsed, 2), "master": sc.master,
        "default_parallelism": sc.defaultParallelism,
        "shuffle_partitions": int(spark.conf.get("spark.sql.shuffle.partitions")),
        "executors": int(spark.conf.get("spark.executor.instances", "0")) or None,
        "scale_factor": args.scale_factor,
        "last_date": str(prices.agg(F.max("date")).first()[0]),
    }
    print(json.dumps(stats, indent=2))
    if args.stats:
        os.makedirs(os.path.dirname(args.stats) or ".", exist_ok=True)
        with open(args.stats, "w") as f:
            json.dump(stats, f, indent=2)
    spark.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
