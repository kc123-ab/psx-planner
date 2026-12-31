#!/bin/bash
# Parallelism experiments for the report. Run on hadoop-master (or in the laptop 'client' container)
# from the repo folder, after raw data is in HDFS at /psx/raw.
#   bash scripts/experiments.sh 4        # 4 = scale factor (copies of the data, so Spark has real work)
# Writes experiments.csv: setup, executors, partitions, seconds
set -e
SCALE=${1:-4}
OUT=experiments.csv
echo "setup,executors,partitions,seconds" > $OUT
run() {  # run <label> <executors> <partitions> <extra spark-submit args...>
  local label=$1 ex=$2 parts=$3; shift 3
  spark-submit "$@" processing/features.py --raw hdfs:///psx/raw --out hdfs:///psx/exp_features \
    --partitions $parts --scale-factor $SCALE --stats /tmp/exp.json > /dev/null 2>&1
  secs=$(python3 -c "import json;print(json.load(open('/tmp/exp.json'))['seconds'])")
  echo "$label,$ex,$parts,$secs" | tee -a $OUT
}
# 1) local mode on the master only (no cluster)
run local-mode 0 8 --master "local[2]"
# 2) YARN with 1 vs 2 worker nodes (one executor per worker)
for ex in 1 2; do run yarn $ex 8 --master yarn --num-executors $ex --executor-cores 2 --executor-memory 1g; done
# 3) partitions on the full cluster
for p in 2 4 8 16; do run yarn-partitions 2 $p --master yarn --num-executors 2 --executor-cores 2 --executor-memory 1g; done
echo "Saved $OUT. Speedup = local-mode seconds / yarn seconds."
