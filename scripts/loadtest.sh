#!/bin/bash
# Kubernetes scaling experiment: requests/second with 1 vs 3 replicas.
# Run on ci-app. Installs 'hey' (HTTP load generator) if missing.
#   bash scripts/loadtest.sh http://localhost
set -e
URL=${1:-http://localhost}
command -v hey >/dev/null || { sudo apt-get install -y hey 2>/dev/null || { curl -fsSL -o /tmp/hey https://hey-release.s3.us-east-2.amazonaws.com/hey_linux_amd64 && sudo install /tmp/hey /usr/local/bin/hey; }; }
BODY='{"amount":10000000,"months":12,"risk":"medium"}'
for n in 1 3; do
  kubectl scale deployment/psx-planner --replicas=$n
  kubectl rollout status deployment/psx-planner --timeout=120s
  sleep 5
  echo "=== $n replica(s) ==="
  hey -z 30s -c 50 -m POST -T application/json -d "$BODY" "$URL/plan" | grep -E "Requests/sec|Average|95%"
done
kubectl scale deployment/psx-planner --replicas=3
