"""Stage 5: accept-only-if-better gate.

The currently deployed model is re-scored on the NEW hold-out months, so both
models are judged on exactly the same data. Each side is scored with its
"eval_model", which was trained without its own hold-out months, so neither has
seen the months it is judged on. The new model is promoted only if its error is lower. On promotion, the new model folder is copied to --current.

    python -m model.gate --new build/model --current /var/lib/psx/models/current
    python -m model.gate --new build/model --current ... --deployed-url http://<ip>/model-info

Prints "model promoted" or "model kept" and writes <new>/gate.json.
Exit code is 0 either way (keeping the old model is a normal outcome);
use --fail-if-kept to make Jenkins mark the build unstable instead.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.request
from pathlib import Path

import joblib
import pandas as pd
from sklearn.metrics import mean_absolute_error


def deployed_info(url: str | None) -> dict | None:
    if not url:
        return None
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read())
    except Exception as exc:
        print(f"could not reach {url}: {exc}")
        return None


def score_current(current: Path, holdout: pd.DataFrame) -> float | None:
    f = current / "model.joblib"
    if not f.exists():
        return None
    bundle = joblib.load(f)
    if "eval_model" not in bundle:  # saved before eval_model existed: no fair score possible
        print("current model has no eval_model; it cannot be scored fairly")
        return None
    feats = bundle["features"]
    if any(c not in holdout.columns for c in feats):
        return None
    return float(mean_absolute_error(holdout["target_vol"], bundle["eval_model"].predict(holdout[feats].astype(float))))


def decide(new_mae: float, current_mae: float | None, min_gain: float = 0.0) -> bool:
    if current_mae is None:
        return True
    # metrics.json stores the MAE with 6 decimals, so compare both at that precision:
    # otherwise rounding alone can make an equally good model look better
    return round(new_mae, 6) < round(current_mae * (1 - min_gain), 6)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", default="build/model")
    ap.add_argument("--current", default="models/current")
    ap.add_argument("--deployed-url", default=None)
    ap.add_argument("--min-gain", type=float, default=0.0, help="required relative improvement, e.g. 0.01")
    ap.add_argument("--fail-if-kept", action="store_true")
    args = ap.parse_args(argv)

    new, current = Path(args.new), Path(args.current)
    new_metrics = json.loads((new / "metrics.json").read_text())
    holdout = pd.read_parquet(new / "holdout.parquet")
    current_mae = score_current(current, holdout)
    live = deployed_info(args.deployed_url)
    if live:
        print(f"deployed app reports model {live.get('model_version')} with MAE {live.get('mae')}")

    promoted = decide(new_metrics["mae"], current_mae, args.min_gain)
    result = {
        "new_version": new_metrics["model_version"], "new_mae": new_metrics["mae"],
        "current_mae_on_same_holdout": current_mae,
        "current_version": (live or {}).get("model_version"),
        "decision": "promoted" if promoted else "kept",
    }
    (new / "gate.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    if promoted:
        if current.exists():
            shutil.rmtree(current)
        shutil.copytree(new, current)
        print("model promoted")
        return 0
    print("model kept")
    return 2 if args.fail_if_kept else 0


if __name__ == "__main__":
    sys.exit(main())
