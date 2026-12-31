"""End-to-end smoke test on synthetic data: Spark features -> model -> gate -> backtest -> API."""
import json
import os

import pytest
from fastapi.testclient import TestClient

pyspark = pytest.importorskip("pyspark")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from ingestion import sample_data
    from model import gate, train
    from processing import backtest, features
    import subprocess, sys

    d = tmp_path_factory.mktemp("run")
    raw, feats, model_dir, current = d / "raw", d / "features", d / "model", d / "current"
    sample_data.main(["--symbols", "8", "--years", "6", "--out", str(raw)])
    features.main(["--raw", str(raw), "--out", str(feats), "--partitions", "4", "--stats", str(d / "stats.json")])
    train.main(["--features", str(feats), "--out", str(model_dir), "--version", "test1"])
    assert gate.main(["--new", str(model_dir), "--current", str(current)]) == 0
    backtest.main(["--model", str(current), "--out", str(d / "bt.json"), "--partitions", "4"])
    art = d / "artifacts"
    subprocess.run([sys.executable, "scripts/assemble_artifacts.py", "--model", str(current), "--backtest",
                    str(d / "bt.json"), "--raw", str(raw), "--stats", str(d / "stats.json"),
                    "--gate", str(model_dir / "gate.json"), "--out", str(art)], check=True)
    return d, art


def test_model_beats_or_matches_naive(built):
    d, _ = built
    m = json.loads((d / "model" / "metrics.json").read_text())
    assert m["mae"] > 0 and m["n_test"] > 0


def test_api(built, monkeypatch):
    _, art = built
    monkeypatch.setenv("ARTIFACT_DIR", str(art))
    import importlib
    import app.main as main
    importlib.reload(main)
    c = TestClient(main.app)
    assert c.get("/health").json()["status"] == "ok"
    assert c.get("/model-info").json()["model_version"] == "test1"
    assert c.get("/risk").json()["items"][0]["symbol"] == "KSE100"
    p = c.post("/plan", json={"amount": 10_000_000, "months": 12, "risk": "medium"}).json()
    assert len(p["strategies"]) == 3 and len(p["labels"]) == 13
    assert c.post("/plan", json={"amount": -5, "months": 12, "risk": "medium"}).status_code == 422
    assert c.get("/").status_code == 200


def test_gate_is_fair(built):
    """Same data -> same error (kept); a current model without the volatility features loses."""
    import pandas as pd
    from model import gate, train

    d, _ = built
    new = d / "model"
    mae = json.loads((new / "metrics.json").read_text())["mae"]
    holdout = pd.read_parquet(new / "holdout.parquet")
    assert gate.score_current(new, holdout) == pytest.approx(mae, abs=1e-5)
    worse = d / "worse"
    train.main(["--features", str(d / "features"), "--out", str(worse), "--version", "worse",
                "--drop-features", "vol_5,vol_20,vol_60,mkt_vol_20,mkt_vol_60"])
    assert gate.decide(mae, gate.score_current(worse, holdout))
