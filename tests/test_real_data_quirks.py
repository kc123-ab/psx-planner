"""Two problems found in the real PSX download: a repeated day and unadjusted splits."""
import pandas as pd
import pytest

from ingestion.common import normalise_prices

pytest.importorskip("pyspark")


def test_repeated_day_is_removed():
    row = {"date": "2024-01-22", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 10}
    assert len(normalise_prices(pd.DataFrame([row, row]), "KSE100")) == 1


def test_split_is_not_a_crash():
    from processing.features import daily_features, spark_session

    days = pd.bdate_range("2024-01-01", periods=130)
    close = [100.0 + i % 2 for i in range(130)]
    split = [c / 5 if i >= 90 else c for i, c in enumerate(close)]  # 5-for-1 split on day 90
    rows = [(s, d.date(), float(c), 1000.0)
            for s, series in (("PLAIN", close), ("SPLIT", split)) for d, c in zip(days, series)]
    spark = spark_session("test-splits", 2)
    try:
        df = spark.createDataFrame(rows, "symbol string, date date, close double, volume double")
        out = pd.DataFrame([r.asDict() for r in daily_features(df).select("symbol", "vol_20", "ma_gap_60").collect()])
    finally:
        spark.stop()
    vol = out.groupby("symbol")["vol_20"].max()
    assert vol["SPLIT"] == pytest.approx(vol["PLAIN"], rel=0.1)
    assert out["ma_gap_60"].abs().max() < 0.05
