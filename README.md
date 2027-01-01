# PSX Investment Planner

An end-to-end **data + MLOps pipeline** on AWS, built for the Parallel and Distributed Computing course.
A Pakistani investor enters an amount, a horizon and a risk level. The app then compares three ways
of investing in the KSE-100 on real history, and shows next month's forecast **risk** (volatility).

Behind the page, every trading day: **psxdata → HDFS → PySpark on a 3-node Hadoop/YARN cluster →
model training → accept-only-if-better gate → Docker Hub → rolling update on Kubernetes (k3s)**,
all driven by **Jenkins** from **GitHub**.

> Historical simulation for education, not financial advice. The model forecasts volatility, not price.

![architecture](docs/architecture.svg)

## What each piece demonstrates

| Course topic | Where it is used |
|---|---|
| Distributed storage | HDFS (NameNode + 2 DataNodes, replication 2), raw batches also copied to S3 |
| Parallel processing | PySpark on YARN: window functions per stock (`processing/features.py`) and ~30,000 strategy simulations (`processing/backtest.py`) |
| CI/CD | `Jenkinsfile`: 8 stages, daily cron on trading days, GitHub webhook on push |
| ML ops | Gradient-boosted trees, held-out evaluation vs a naive baseline, gate that keeps a worse model out |
| Containers | `Dockerfile`, images `khuldoon1234/psx-planner:build-N` and `:latest` on Docker Hub |
| Orchestration | k3s Deployment with 3 replicas, readiness/liveness probes, zero-downtime rolling update, self-healing |
| Cloud | 4 EC2 instances in ap-south-1, Elastic IP, security group, S3 |

## Pipeline stages

| # | Stage | Code | Output |
|---|---|---|---|
| 1 | Ingestion | `ingestion/ingest.py` | `raw/ingest_date=YYYY-MM-DD/prices.parquet` (local, HDFS, S3) |
| 2 | Validation | `ingestion/validate.py` | PASS/FAIL, build stops on bad data |
| 3 | Spark processing | `processing/features.py` | monthly feature table on HDFS |
| 4 | Modeling | `model/train.py` | `model.joblib`, `metrics.json`, risk forecasts |
| 5 | Gate | `model/gate.py` | "model promoted" or "model kept" |
| 6 | Backtest | `processing/backtest.py` | strategy results for every historical window |
| 7 | Build + push | `Dockerfile` | new image tags on Docker Hub |
| 8 | Deploy | `k8s/` | new version live, no downtime |

## Run it on your laptop

On Windows, use Ubuntu in WSL (see the note at the top of `docs/GUIDE.md`); Spark usually cannot save files in plain PowerShell.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-pipeline.txt     # Spark also needs Java 17: sudo apt install openjdk-17-jre-headless

python -m ingestion.ingest --mode backfill --limit 10    # real PSX data, 10 stocks (drop --limit for all 100)
# or, with no internet: python -m ingestion.sample_data   (SYNTHETIC data, for testing only)
python -m ingestion.validate
python -m processing.features
python -m model.train
python -m model.gate --new build/model --current models/current
python -m processing.backtest --model models/current
python scripts/assemble_artifacts.py --model models/current
uvicorn app.main:app --reload                            # open http://127.0.0.1:8000
```

Tests: `python -m pytest -q`

Laptop Hadoop cluster (1 master + 2 workers in Docker): see `hadoop/docker-compose.yml`.

## API

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | probe for Kubernetes |
| GET | `/market` | KSE-100 last value and change |
| GET | `/risk` | next month's risk for KSE-100 and 10 large stocks |
| GET | `/model-info` | model version, error, pipeline status, pod name |
| POST | `/plan` | `{amount, months, risk}` → three strategy curves and summaries |

## Repository layout

```
ingestion/   ingest.py, kaggle_backfill.py, validate.py, sample_data.py
processing/  features.py, backtest.py          (PySpark)
model/       train.py, gate.py                 (scikit-learn, CPU)
planner/     strategies.py                     (shared by Spark job and API)
app/         main.py + static/ (HTML, CSS, JS, Chart.js)
k8s/         deployment, service, ingress, hpa
hadoop/      Hadoop/Spark config + laptop docker-compose cluster
scripts/     EC2 setup, Spark-on-YARN runner, experiments, load test
docs/        GUIDE.md: step-by-step build and demo guide
Jenkinsfile, Dockerfile
```

## Data sources

* [psxdata](https://pypi.org/project/psxdata/) (MIT): daily OHLCV, KSE-100 constituents, sectors.
* Kaggle KSE-100 daily history: one-time index backfill (`ingestion/kaggle_backfill.py`).
* [PSX data portal](https://dps.psx.com.pk/downloads): fallback and cross-check.
* hi testing jenkins
* test of hadoop
