#!/bin/bash
# Run the Spark jobs on the LAPTOP Hadoop cluster (inside the 'client' container):
#   docker compose exec client bash /work/scripts/run_spark_local_cluster.sh
# Expects data/raw (from ingestion) and models/current (from a local train + gate run).
set -e
cd /work
hdfs dfs -mkdir -p /psx/raw
hdfs dfs -put -f data/raw/* /psx/raw/
time spark-submit --master yarn --num-executors 2 processing/features.py \
  --raw hdfs:///psx/raw --out hdfs:///psx/features --stats data/features_stats.json
rm -rf data/features && hdfs dfs -get /psx/features data/features
if [ -f models/current/index_monthly.json ]; then
  spark-submit --master yarn --num-executors 2 processing/backtest.py \
    --model models/current --out build/backtest_summary.json
fi
echo "Done. Open http://localhost:8088 to see the finished applications."
