"""FastAPI app: JSON endpoints + the one-page front end (app/static).

    uvicorn app.main:app --reload            # laptop, http://127.0.0.1:8000
"""
from __future__ import annotations

import json
import os
import socket
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from planner.strategies import run_all, suggested_split

BASE = Path(__file__).resolve().parent
ARTIFACTS = Path(os.environ.get("ARTIFACT_DIR", BASE / "artifacts"))
POD = os.environ.get("HOSTNAME", socket.gethostname())
LIVE_QUOTES = os.environ.get("LIVE_QUOTES", "0") == "1"
PKT = timezone(timedelta(hours=5))

app = FastAPI(title="PSX Investment Planner", version="1.0")


@lru_cache(maxsize=None)
def artifact(name: str):
    path = ARTIFACTS / name
    if not path.exists():
        raise HTTPException(503, f"{name} not built yet; run the pipeline first")
    return json.loads(path.read_text())


class PlanRequest(BaseModel):
    amount: float = Field(10_000_000, gt=0, le=1e12, description="PKR")
    months: int = Field(12, ge=1, le=36)
    risk: Literal["low", "medium", "high"] = "medium"


@app.get("/health")
def health():
    return {"status": "ok", "pod": POD}


_live_cache: dict = {}


def _market_open(now: datetime) -> bool:
    local = now.astimezone(PKT)
    return local.weekday() < 5 and (9, 30) <= (local.hour, local.minute) <= (15, 30)


@app.get("/market")
def market():
    data = dict(artifact("market.json"))
    data["live"] = None
    if LIVE_QUOTES and _market_open(datetime.now(timezone.utc)):
        if time.time() - _live_cache.get("t", 0) > 900:
            try:
                import psxdata
                q = psxdata.quote("KSE100")
                _live_cache.update(t=time.time(), v=q.iloc[0].to_dict() if len(q) else None)
            except Exception:
                _live_cache.update(t=time.time(), v=None)
        data["live"] = _live_cache.get("v")
    return data


@app.get("/risk")
def risk():
    return artifact("risk.json")


@app.get("/model-info")
def model_info():
    return {**artifact("metrics.json"), "pipeline": artifact("pipeline.json"), "pod": POD}


@app.post("/plan")
def plan(req: PlanRequest):
    monthly = artifact("index_monthly.json")
    if len(monthly) < req.months + 1:
        raise HTTPException(400, f"only {len(monthly) - 1} months of history available")
    window = monthly[-(req.months + 1):]
    prices = [m["close"] for m in window]
    risks = [m["risk"] for m in window]
    results = run_all(prices, req.amount, risks, req.risk)
    hist = artifact("backtest_summary.json")["by_horizon_risk"].get(f"{req.months}|{req.risk}")
    if hist:
        hist = {"windows": hist["windows"], "strategies": [
            {**s, "median_value": round(s["median_multiple"] * req.amount, 2),
             "worst_value": round(s["worst_multiple"] * req.amount, 2)} for s in hist["strategies"]]}
    return {
        "request": req.model_dump(),
        "period": {"from": window[0]["month"], "to": window[-1]["month"]},
        "labels": [m["month"] for m in window],
        "risk_by_month": risks,
        "strategies": [{**r.summary(req.amount), "values": [round(v, 2) for v in r.values]} for r in results],
        "history": hist,
        "suggestion": suggested_split(req.amount, req.months, monthly[-1]["risk"], req.risk),
        "disclaimer": "Historical simulation for education, not financial advice.",
    }


@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
