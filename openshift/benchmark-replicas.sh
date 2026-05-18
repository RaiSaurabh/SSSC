#!/usr/bin/env bash

set -euo pipefail

NAMESPACE="${1:-sssc}"
REPLICA_SET="${2:-1,2,3,4}"
STAGES="${3:-500x25,1000x50,1500x100,2000x150,3000x200}"
MIN_SUCCESS_RATE="${4:-99.0}"
TIMEOUT_SECONDS="${5:-60.0}"
CANDIDATE_LIMIT="${6:-500}"

echo "Using namespace: ${NAMESPACE}"
oc project "${NAMESPACE}" >/dev/null

ROUTE_HOST="$(oc get route pet-admit-card -o jsonpath='{.spec.host}')"
if [[ -z "${ROUTE_HOST}" ]]; then
  echo "pet-admit-card route was not found."
  exit 1
fi

echo "Benchmark target route: https://${ROUTE_HOST}"
echo "Replica sweep: ${REPLICA_SET}"
echo

for REPLICAS in ${REPLICA_SET//,/ }; do
  echo "============================================================"
  echo "Benchmarking ${REPLICAS} web replicas"
  echo "============================================================"

  if oc get hpa pet-admit-card >/dev/null 2>&1; then
    oc patch hpa pet-admit-card --type=merge -p "{\"spec\":{\"minReplicas\":${REPLICAS},\"maxReplicas\":${REPLICAS}}}" >/dev/null
  fi

  oc scale deployment/pet-admit-card --replicas="${REPLICAS}" >/dev/null
  oc rollout status deployment/pet-admit-card

  curl -s -X POST "https://${ROUTE_HOST}/admin/load-test/start" \
    -H "Content-Type: application/json" \
    -d "{
      \"stages\": [\"${STAGES//,/\",\"}\"],
      \"min_success_rate\": ${MIN_SUCCESS_RATE},
      \"timeout_seconds\": ${TIMEOUT_SECONDS},
      \"candidate_limit\": ${CANDIDATE_LIMIT}
    }" >/dev/null

  while true; do
    STATUS_JSON="$(curl -s "https://${ROUTE_HOST}/admin/load-test/status")"
    STATUS="$(python3 - <<'PY' "${STATUS_JSON}"
import json, sys
print(json.loads(sys.argv[1]).get("status", "unknown"))
PY
)"
    if [[ "${STATUS}" != "running" ]]; then
      break
    fi
    sleep 2
  done

  python3 - <<'PY' "${REPLICAS}" "${STATUS_JSON}"
import json, sys

replicas = sys.argv[1]
status = json.loads(sys.argv[2])
print(f"replicas={replicas}")
print(f"status={status.get('status')}")
print(f"best_stable_stage={status.get('best_stable_stage')}")
print(f"best_stable_tps={status.get('best_stable_tps')}")
for stage in status.get("stages", []):
    print(
        f"  stage={stage['requests']}x{stage['concurrency']} "
        f"tps={stage['requests_per_second']:.2f} "
        f"success={stage['success_rate']:.2f}% "
        f"p95={stage['p95_latency_ms']:.2f}ms"
    )
PY
  echo
done
