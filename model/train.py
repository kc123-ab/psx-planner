"""Stage 4: train the volatility model (CPU, scikit-learn gradient-boosted trees).

Target: realised volatility over the next 21 trading days, per stock and for the
KSE-100. Evaluated on the most recent 12 held-out months against the naive
baseline "next month = last month" (vol_20).

    python -m model.train --features data/features --out build/model
    python -m model.train --drop-features vol_5,vol_20,vol_60   # deliberately worse model (gate experiment)

Writes to --out: model.joblib, metrics.json, risk.json, index_monthly.json, holdout.parquet
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

INDEX_SYMBOL = "KSE100"
ALL_FEATURES = [
    "vol_5", "vol_20", "vol_60", "ret_5", "ret_20", "ret_60",
    "ma_gap_5", "ma_gap_20", "ma_gap_60", "volume_change",
    "mkt_vol_20", "mkt_vol_60", "sector_id",
]
HOLDOUT_MONTHS = 12
BUCKETS = ("low", "medium", "high")


def load_features(path: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df["month"] = pd.to_datetime(df["month"])
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values(["symbol", "month"]).reset_index(drop=True)


def new_model() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(
        max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
        min_samples_leaf=40, l2_regularization=1.0, random_state=42)


def split(df: pd.DataFrame, holdout: int = HOLDOUT_MONTHS):
    labelled = df.dropna(subset=["target_vol"])
    months = np.sort(labelled["month"].unique())
    cut = months[-holdout] if len(months) > holdout else months[len(months) // 2]
    return labelled[labelled["month"] < cut], labelled[labelled["month"] >= cut]


def risk_thresholds(train: pd.DataFrame) -> dict[str, list[float]]:
    """Per-symbol tertiles of past realised volatility -> low / medium / high."""
    q = train.groupby("symbol")["target_vol"].quantile([1 / 3, 2 / 3]).unstack()
    out = {s: [float(r.iloc[0]), float(r.iloc[1])] for s, r in q.iterrows()}
    out["_default"] = [float(train["target_vol"].quantile(1 / 3)),
                       float(train["target_vol"].quantile(2 / 3))]
    return out


def bucket(value: float, symbol: str, thresholds: dict) -> str:
    lo, hi = thresholds.get(symbol, thresholds["_default"])
    return "low" if value < lo else ("medium" if value < hi else "high")


def walk_forward_index(df: pd.DataFrame, features: list[str], min_years: int = 3) -> pd.Series:
    """Out-of-sample forecasts for every KSE-100 month: for each calendar year,
    train only on months before it. Early years fall back to the naive vol_20."""
    idx = df[df["symbol"] == INDEX_SYMBOL].copy()
    preds = pd.Series(idx["vol_20"].values, index=idx.index, dtype=float)
    labelled = df.dropna(subset=["target_vol"])
    first_year = df["month"].dt.year.min()
    for year in sorted(idx["month"].dt.year.unique()):
        if year < first_year + min_years:
            continue
        train = labelled[labelled["date"] < pd.Timestamp(year=year, month=1, day=1) - pd.Timedelta(days=35)]
        if len(train) < 200:
            continue
        m = new_model().fit(train[features], train["target_vol"])
        rows = idx[idx["month"].dt.year == year]
        preds.loc[rows.index] = m.predict(rows[features])
    return preds


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="data/features")
    ap.add_argument("--out", default="build/model")
    ap.add_argument("--version", default=os.environ.get("BUILD_NUMBER"))
    ap.add_argument("--drop-features", default="", help="comma list, for the gate experiment")
    ap.add_argument("--top", type=int, default=10, help="stocks shown on the page")
    args = ap.parse_args(argv)

    drop = {f for f in args.drop_features.split(",") if f}
    features = [f for f in ALL_FEATURES if f not in drop]
    df = load_features(args.features)
    df[features] = df[features].astype(float)
    train, test = split(df)

    model = new_model().fit(train[features], train["target_vol"])
    mae = mean_absolute_error(test["target_vol"], model.predict(test[features]))
    baseline = mean_absolute_error(test["target_vol"], test["vol_20"])

    # Final model for live forecasts uses every labelled month. The gate must not score
    # it on the hold-out (it has seen those months), so `model` is saved as eval_model.
    labelled = df.dropna(subset=["target_vol"])
    final = new_model().fit(labelled[features], labelled["target_vol"])
    thresholds = risk_thresholds(labelled)

    latest = df.sort_values("month").groupby("symbol").tail(1).copy()
    latest["forecast_vol"] = final.predict(latest[features])
    latest["risk"] = [bucket(v, s, thresholds) for v, s in zip(latest["forecast_vol"], latest["symbol"])]
    recent = df[df["month"] >= df["month"].max() - pd.DateOffset(months=12)]
    traded = (recent["close"] * recent["volume"]).groupby(recent["symbol"]).mean()
    latest["traded_value"] = latest["symbol"].map(traded).fillna(0)
    stocks = latest[latest["symbol"] != INDEX_SYMBOL].nlargest(args.top, "traded_value")
    shown = pd.concat([latest[latest["symbol"] == INDEX_SYMBOL], stocks])

    version = args.version or datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    data_date = str(df["date"].max().date())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": final, "eval_model": model, "features": features, "thresholds": thresholds}, out / "model.joblib")
    test[["symbol", "month", "target_vol", *ALL_FEATURES]].to_parquet(out / "holdout.parquet", index=False)

    metrics = {
        "model_version": str(version), "mae": round(float(mae), 6),
        "baseline_mae": round(float(baseline), 6),
        "improvement_vs_baseline": round(float(1 - mae / baseline), 4) if baseline else None,
        "holdout_months": HOLDOUT_MONTHS, "n_train": int(len(train)), "n_test": int(len(test)),
        "features": features, "data_date": data_date,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "algorithm": "HistGradientBoostingRegressor (scikit-learn, CPU)",
    }
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))

    risk = {
        "data_date": data_date, "horizon": "next 21 trading days",
        "items": [{"symbol": r.symbol, "sector": r.sector, "forecast_vol": round(float(r.forecast_vol), 4),
                   "risk": r.risk} for r in shown.itertuples()],
    }
    (out / "risk.json").write_text(json.dumps(risk, indent=2))

    idx = df[df["symbol"] == INDEX_SYMBOL].copy()
    if not idx.empty:
        idx["forecast_vol"] = walk_forward_index(df, features)
        idx["risk"] = [bucket(v, INDEX_SYMBOL, thresholds) for v in idx["forecast_vol"]]
        index_monthly = [{"month": m.strftime("%Y-%m"), "close": round(float(c), 2),
                          "forecast_vol": round(float(v), 4), "risk": r}
                         for m, c, v, r in zip(idx["month"], idx["close"], idx["forecast_vol"], idx["risk"])]
        (out / "index_monthly.json").write_text(json.dumps(index_monthly))

    print(json.dumps(metrics, indent=2))
    print(f"MAE on last {HOLDOUT_MONTHS} held-out months: {mae:.4f} (naive baseline {baseline:.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
