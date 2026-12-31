# Build guide: from laptop to AWS in two weeks

The code is already written and tested. Your job is to **run it, put it on AWS, and record the results**.
Every phase ends with something you can see working. Commands say whether they are for
**PowerShell** (your laptop) or **bash** (an EC2 instance over SSH).

> **Use Ubuntu for the laptop steps.** On Windows, Spark usually fails when it saves files unless extra Hadoop
> tools are installed. Run `wsl --install -d Ubuntu-24.04` in PowerShell, then type the laptop commands in Ubuntu:
> `sudo apt install -y openjdk-17-jre-headless python3-venv git gh zip unzip`, `python3 -m venv .venv`,
> `source .venv/bin/activate`. The `python -m ...` and `docker ...` commands are the same. In Docker Desktop, turn on
> Settings > Resources > WSL integration > Ubuntu-24.04.

> Never paste tokens or passwords into chat or into a file in this repo. They go only into Jenkins credentials.

## Two-week schedule

| Days | Phase | Done when | AWS cost |
|---|---|---|---|
| 1 (Dec 16–17) | 1. Laptop setup + real data | `data/raw` has 20 years of KSE-100 stocks, validation PASS | none |
| 2 | 2–4. Features, model, backtest, app on laptop | page at http://127.0.0.1:8000 shows real results | none |
| 3 | 5. Docker image on Docker Hub | `docker run` serves the page | none |
| 4 | 6a. Laptop Hadoop cluster | Spark job shows on http://localhost:8088 with 2 workers | none |
| 5–6 | 6b. EC2: launch 4 instances, Hadoop on 3 | `yarn node -list` shows 2 workers; features job succeeds on YARN | starts |
| 7 | 7. k3s on ci-app | page loads at the Elastic IP, pod name changes on refresh | |
| 8–9 | 8. Jenkins pipeline | push + scheduled run both green; worse model is kept | |
| 10–11 | 9. Experiments | `experiments.csv`, load-test numbers, screenshots | Hadoop on only while measuring |
| 12–13 | Report + demo rehearsal | 10-minute demo runs end to end | |
| 14 | Buffer | | stop/terminate what you don't need |

Stop the 3 Hadoop instances whenever you are not working on them (EC2 → select → Instance state → Stop).
Set `SPARK_MODE=local` in Jenkins while they are stopped, so the pipeline still runs.

---

## Phase 1: Laptop setup + real data

1. Install **Python 3.11 or newer** from python.org (tick "Add python.exe to PATH").
2. Install **Java 17** (Spark needs it). PowerShell: `winget install EclipseAdoptium.Temurin.17.JDK`, then close and reopen PowerShell.
3. Install **Git** and **Docker Desktop** if they are not already installed.
4. Clone the repo (PowerShell):
   ```powershell
   cd C:\pdc
   git clone https://github.com/kc123-ab/psx-planner.git
   cd psx-planner
   py -3.11 -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements-pipeline.txt
   ```
   If `Activate.ps1` is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
5. Quick test with 10 stocks: `python -m ingestion.ingest --mode backfill --limit 10`
   (do not validate yet: with 10 stocks it says FAIL because the other 90 are missing)
6. Full backfill (about 100 stocks; takes a while because PSX limits request speed):
   `python -m ingestion.ingest --mode backfill`
7. KSE-100 **index** history: if the log says "KSE100 index history not available from psxdata",
   download the Kaggle KSE-100 dataset CSV (kaggle.com → search "KSE-100 index" → Download), then run
   `python -m ingestion.kaggle_backfill C:\Users\<you>\Downloads\<file>.csv`
8. `python -m ingestion.validate` must print `RESULT: PASS`.

Delete the `data\raw\ingest_date=synthetic` folder if it exists, so test data never mixes with real data.

## Phases 2–4: Features, model, backtest, app (PowerShell, venv active)

```powershell
python -m processing.features                       # PySpark local mode
python -m model.train                               # prints MAE vs naive baseline
python -m model.gate --new build/model --current models/current
python -m processing.backtest --model models/current
python scripts/assemble_artifacts.py --model models/current
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000. Enter 10000000, 12 months, Medium. Take a screenshot for the report.
`python -m pytest -q` should show all tests passing.

## Phase 5: Docker image

1. Docker Hub → Account settings → Personal access tokens → Generate (Read & Write). Copy it somewhere safe.
2. PowerShell:
   ```powershell
   docker login -u khuldoon1234          # paste the token as the password
   docker build -t khuldoon1234/psx-planner:latest .
   docker run --rm -p 8000:8000 khuldoon1234/psx-planner:latest
   docker push khuldoon1234/psx-planner:latest
   ```
   The image contains `app/artifacts`, so run `assemble_artifacts.py` before building.

## Phase 6a: Hadoop cluster on your laptop

Docker Desktop → Settings → Resources → give it at least 6 GB memory. Then in PowerShell:
```powershell
cd hadoop
docker compose up -d --build        # first time downloads Hadoop + Spark (~1 GB)
docker compose exec client bash /work/scripts/run_spark_local_cluster.sh
```
* HDFS UI: http://localhost:9870 (Datanodes tab shows 2 live nodes)
* YARN UI: http://localhost:8088 (psx-features and psx-backtest show as FINISHED)

`docker compose down` stops it. This is where you develop. Use EC2 only for the measured runs and the demo.

## Phase 6b: EC2 + Hadoop cluster

**Launch the instances** (EC2 console, region **Asia Pacific (Mumbai) ap-south-1**):

1. Billing → Budgets → Create budget → Zero-spend or $20 monthly budget with an email alert.
2. EC2 → Security Groups → Create: name `psx-sg`.
   * Inbound: SSH 22 from `0.0.0.0/0` (key-only login; "My IP" picked IPv6 last time), HTTP 80 from anywhere,
     Custom TCP 8080 from anywhere (Jenkins), 9870 and 8088 **only from your and your partner's IPv4**.
     Never open 8088 to everyone: this Hadoop setup has no password, so anyone could run programs on it.
   * Save, then edit it again and add: **All traffic**, source = `psx-sg` itself (lets the 4 machines talk).
3. EC2 → Launch instances, Ubuntu Server 24.04 LTS, your existing key pair, security group `psx-sg`, 30 GB gp3:
   * 1 × `t3.large` named **ci-app**
   * 3 × `t3.medium` named **hadoop-master**, **hadoop-worker-1**, **hadoop-worker-2**
4. Elastic IPs → Allocate → Associate with **ci-app**.
5. Write down the **private IPv4** of hadoop-master (instance details page, e.g. 172.31.x.x).

**Install Hadoop** (bash, on each of the 3 Hadoop nodes. SSH from PowerShell:
`ssh -i C:\path\key.pem ubuntu@<public-ip>`):
```bash
git clone https://github.com/kc123-ab/psx-planner.git && cd psx-planner
sudo bash scripts/ec2/setup_hadoop_node.sh master <MASTER_PRIVATE_IP>   # on hadoop-master
sudo bash scripts/ec2/setup_hadoop_node.sh worker <MASTER_PRIVATE_IP>   # on each worker
mkdir -p ~/psx/raw    # on hadoop-master only; Jenkins copies the prices here
```
Check on hadoop-master: `hdfs dfsadmin -report` (2 live datanodes) and `yarn node -list` (2 nodes).
YARN UI: `http://<master-public-ip>:8088`.

## Phase 7: k3s on ci-app

```bash
git clone https://github.com/kc123-ab/psx-planner.git && cd psx-planner
sudo bash scripts/ec2/setup_ci_app.sh      # Jenkins + Docker + k3s + AWS CLI; prints the Jenkins password
# not the whole k8s/ folder: hpa.yaml can cut the 3 copies down to 2
kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml -f k8s/ingress.yaml
kubectl get pods -o wide                   # 3 pods Running
```
Open `http://<Elastic IP>/`. Refresh a few times and watch "Served by pod" change.

## Phase 8: Jenkins

1. Open `http://<Elastic IP>:8080`, paste the password, **Install suggested plugins**, create your admin user.
2. Manage Jenkins → Plugins → Available: install **SSH Agent** and **GitHub** (if not already there).
3. Manage Jenkins → Credentials → System → Global → Add credentials:
   * Kind *Username with password*, ID **`dockerhub`**: username `khuldoon1234`, password = Docker Hub token.
   * Kind *SSH Username with private key*, ID **`hadoop-ssh`**: username `ubuntu`, paste the contents of your `.pem`.
   The IDs must match exactly; the Jenkinsfile uses `DOCKER_USER` / `DOCKER_PASS` inside them.
4. Manage Jenkins → System → Global properties → Environment variables:
   `HADOOP_MASTER` = master private IP, `S3_BUCKET` = your bucket name (optional; create it in S3 first, and give
   ci-app an IAM role with S3 access: EC2 → instance → Actions → Security → Modify IAM role).
5. New Item → `psx-planner` → **Pipeline** → Pipeline script from SCM → Git → your repo URL →
   Branch Specifier **`*/main`** (not `*/master`) → Script path `Jenkinsfile` → tick **GitHub hook trigger** → Save.
6. GitHub repo → Settings → Webhooks → Add: Payload URL `http://<Elastic IP>:8080/github-webhook/`, content type JSON.
7. **Build with Parameters** → tick FORCE_INGEST for the first run (backfills 20 years; slow) → Build.
8. Gate test: Build with Parameters → DROP_FEATURES = `vol_5,vol_20,vol_60,mkt_vol_20,mkt_vol_60` → the
   Gate stage log says **model kept** and the page's model version does not change.

## Phase 9: Experiments (for the report)

* **Spark scaling and partitions** (bash, on hadoop-master, in the repo folder, after one pipeline run):
  `bash scripts/experiments.sh 4` → `experiments.csv`. Plot time vs executors and vs partitions.
  The scale factor copies the data 4 times so Spark has enough work for the speedup to show; say so in the report.
* **Kubernetes scaling** (bash, on ci-app): `bash scripts/loadtest.sh http://localhost` → requests/second for 1 vs 3 replicas.
* **Self-healing**: `kubectl delete pod <one pod>`, then `kubectl get pods -w` shows a new pod; the page keeps working.

## Demo script (10 minutes)

1. Page: 10,000,000 PKR, 12 months, Medium → three curves + risk forecast.
2. Pipeline status: data date, model version, error vs naive baseline.
3. Refresh: pod name changes (load balancing across 3 replicas).
4. Push a small change to GitHub → Jenkins starts by itself → stage view.
5. YARN UI: the Spark job running on the workers.
6. Build finishes → refresh → new build number, no downtime.
7. `kubectl delete pod …` → Kubernetes recreates it.

## Viva notes

* **Why volatility, not price?** Volatility clusters (calm and turbulent periods last), so it is forecastable.
  Our model beats the naive "next month = last month" baseline; price direction is close to a coin flip.
* **Is the backtest honest?** The risk-aware strategy uses walk-forward forecasts: for each year, the model
  is trained only on data before that year.
* **Where is the parallelism?** HDFS stores blocks on 2 DataNodes; Spark computes per-stock windows in
  parallel partitions on YARN executors; the backtest runs ~30,000 independent simulations as a Spark job;
  Kubernetes runs 3 replicas behind a load balancer.
