#!/usr/bin/env bash

set -euo pipefail

NAMESPACE="${1:-sssc}"
IMAGE_STREAM_NAMESPACE="${2:-$NAMESPACE}"
IMAGE_NAME="${3:-pet-admit-card:latest}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "Using namespace: ${NAMESPACE}"
oc project "${NAMESPACE}"

echo
read -r -s -p "Enter ADMIT_CARD_FILENAME_SECRET: " ADMIT_CARD_FILENAME_SECRET
echo
if [[ -z "${ADMIT_CARD_FILENAME_SECRET}" ]]; then
  echo "ADMIT_CARD_FILENAME_SECRET cannot be empty."
  exit 1
fi

echo
read -r -p "Is RWX shared storage available in this OpenShift cluster? [y/N]: " HAS_RWX
HAS_RWX="${HAS_RWX:-N}"

if [[ "${HAS_RWX}" =~ ^[Yy]$ ]]; then
  DEPLOYMENT_TEMPLATE="${SCRIPT_DIR}/deployment-postgres.yaml"
  USE_SHARED_RWX="true"
  echo
  oc get storageclass || true
  echo
  read -r -p "Enter the RWX-capable storage class name to use for admit-card files: " RWX_STORAGE_CLASS
  if [[ -z "${RWX_STORAGE_CLASS}" ]]; then
    echo "RWX storage class name cannot be empty when RWX mode is selected."
    exit 1
  fi
  if ! oc get storageclass "${RWX_STORAGE_CLASS}" >/dev/null 2>&1; then
    echo "StorageClass '${RWX_STORAGE_CLASS}' was not found in cluster '${NAMESPACE}'."
    echo "Run 'oc get storageclass' and rerun this script with a valid RWX-capable class."
    exit 1
  fi
  echo "Using RWX shared-storage mode with separate web and worker deployments and storage class '${RWX_STORAGE_CLASS}'."
else
  DEPLOYMENT_TEMPLATE="${SCRIPT_DIR}/deployment-postgres-fallback.yaml"
  USE_SHARED_RWX="false"
  echo "Using fallback mode: single app deployment with worker sidecar and pod-local shared storage."
fi

echo "Deleting existing app resources..."
oc delete route pet-admit-card --ignore-not-found
oc delete service pet-admit-card --ignore-not-found
oc delete deployment pet-admit-card --ignore-not-found
oc delete secret pet-admit-card-secrets --ignore-not-found
oc delete configmap pet-admit-card-config --ignore-not-found
oc delete servicemonitor pet-admit-card --ignore-not-found || true
oc delete deployment pet-admit-card-worker --ignore-not-found
oc delete pvc pet-admit-card-files --ignore-not-found

echo "Deleting existing Postgres resources..."
oc delete service pet-postgres --ignore-not-found
oc delete deployment pet-postgres --ignore-not-found
oc delete secret pet-postgres-secret --ignore-not-found
oc delete pvc pet-postgres-data --ignore-not-found

echo "Deleting build resources..."
oc delete bc pet-admit-card --ignore-not-found
oc delete is pet-admit-card --ignore-not-found

echo "Creating binary build config..."
oc new-build --name=pet-admit-card --binary --strategy=docker >/dev/null 2>&1 || true

echo "Starting fresh image build..."
oc start-build pet-admit-card --from-dir="${PROJECT_ROOT}" --follow

echo "Applying PostgreSQL resources..."
oc apply -f "${SCRIPT_DIR}/postgres-secret.template.yaml"
oc apply -f "${SCRIPT_DIR}/postgres-pvc.yaml"
oc apply -f "${SCRIPT_DIR}/postgres-deployment.yaml"
oc apply -f "${SCRIPT_DIR}/postgres-service.yaml"

if [[ "${USE_SHARED_RWX}" == "true" ]]; then
  TMP_ADMIT_CARD_PVC="$(mktemp)"
  sed "s|YOUR_RWX_STORAGE_CLASS|${RWX_STORAGE_CLASS}|g" "${SCRIPT_DIR}/admit-card-pvc.yaml" > "${TMP_ADMIT_CARD_PVC}"
  oc apply -f "${TMP_ADMIT_CARD_PVC}"
  rm -f "${TMP_ADMIT_CARD_PVC}"
fi

echo "Waiting for PostgreSQL rollout before deploying the app..."
oc rollout status deployment/pet-postgres

echo "Applying app config and secrets..."
oc apply -f "${SCRIPT_DIR}/configmap.yaml"
TMP_APP_SECRET="$(mktemp)"
ESCAPED_ADMIT_CARD_FILENAME_SECRET="$(printf '%s' "${ADMIT_CARD_FILENAME_SECRET}" | sed -e 's/[\\/&|]/\\&/g')"
sed "s|change_me_to_a_long_random_secret|${ESCAPED_ADMIT_CARD_FILENAME_SECRET}|g" "${SCRIPT_DIR}/app-secret.template.yaml" > "${TMP_APP_SECRET}"
oc apply -f "${TMP_APP_SECRET}"
rm -f "${TMP_APP_SECRET}"

TMP_DEPLOYMENT="$(mktemp)"
sed "s|YOUR_NAMESPACE|${IMAGE_STREAM_NAMESPACE}|g" "${DEPLOYMENT_TEMPLATE}" > "${TMP_DEPLOYMENT}"
oc apply -f "${TMP_DEPLOYMENT}"
rm -f "${TMP_DEPLOYMENT}"

if [[ "${USE_SHARED_RWX}" == "true" ]]; then
  TMP_WORKER_DEPLOYMENT="$(mktemp)"
  sed "s|YOUR_NAMESPACE|${IMAGE_STREAM_NAMESPACE}|g" "${SCRIPT_DIR}/generation-worker-deployment.yaml" > "${TMP_WORKER_DEPLOYMENT}"
  oc apply -f "${TMP_WORKER_DEPLOYMENT}"
  rm -f "${TMP_WORKER_DEPLOYMENT}"
fi

echo "Applying service, route, and metrics monitor..."
oc apply -f "${SCRIPT_DIR}/service.yaml"
oc apply -f "${SCRIPT_DIR}/route.yaml"
oc apply -f "${SCRIPT_DIR}/servicemonitor.yaml" || true

echo "Waiting for app rollout..."
oc rollout status deployment/pet-admit-card

if [[ "${USE_SHARED_RWX}" == "true" ]]; then
  echo "Waiting for worker rollout..."
  oc rollout status deployment/pet-admit-card-worker
fi

echo "Applying HPA manifests..."
oc apply -f "${SCRIPT_DIR}/hpa.yaml"
if [[ "${USE_SHARED_RWX}" == "true" ]]; then
  oc apply -f "${SCRIPT_DIR}/hpa-worker.yaml"
fi

echo "Current pods:"
oc get pods

echo "Current route:"
oc get route pet-admit-card

echo "Current HPAs:"
oc get hpa

echo "Fresh deployment complete."
