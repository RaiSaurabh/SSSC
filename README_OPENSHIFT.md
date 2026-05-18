# OpenShift Deployment Guide

This repo supports two OpenShift modes:

- `RWX mode`
  Shared storage for generated admit-card JSON files, separate web and worker deployments.
- `Fallback mode`
  Single web pod with worker sidecar and pod-local storage when no RWX storage class exists.

## Recommended Deploy

From [/Users/sarai/Documents/codex_workspace](/Users/sarai/Documents/codex_workspace):

```bash
oc project sssc
bash openshift/redeploy-from-scratch.sh sssc sssc
```

The script asks for:

- `ADMIT_CARD_FILENAME_SECRET`
- whether RWX shared storage is available
- the RWX storage class name if RWX mode is selected

## After Deploy

```bash
ROUTE_HOST=$(oc get route pet-admit-card -o jsonpath='{.spec.host}')
curl "https://$ROUTE_HOST/health/ready"
curl -X POST "https://$ROUTE_HOST/admin/generation/start"
curl "https://$ROUTE_HOST/admin/generation/status"
```

Wait for generation to finish before testing student-facing requests or load tests.

## Built-In Load Test

Start:

```bash
curl -X POST "https://$ROUTE_HOST/admin/load-test/start" \
  -H "Content-Type: application/json" \
  -d '{
    "stages": ["500x25", "1000x50", "1500x100", "2000x150", "3000x200"],
    "min_success_rate": 99.0,
    "timeout_seconds": 60.0,
    "candidate_limit": 500
  }'
```

Status:

```bash
curl "https://$ROUTE_HOST/admin/load-test/status"
```

## Replica vs TPS Benchmark

Benchmark exact replica counts:

```bash
bash openshift/benchmark-replicas.sh sssc 1,2,3,4
```

Example with custom stages:

```bash
bash openshift/benchmark-replicas.sh sssc 1,2,3,4,5 "500x25,1000x50,1500x75,2000x100"
```

The script:

- scales `pet-admit-card` to each replica count
- pins HPA min/max to that count when HPA exists
- triggers the built-in load test
- prints stage TPS, success rate, and p95 latency for each replica count

## In-Cluster Benchmark Pod

If you want the standalone pod-based benchmark too:

```bash
oc delete pod pet-admit-card-load-test --ignore-not-found
sed \
  -e "s|YOUR_NAMESPACE|sssc|g" \
  openshift/load-test-pod.yaml | oc apply -f -
oc logs -f pod/pet-admit-card-load-test
```

## Storage Guidance

Use `RWX mode` only when the cluster has a real shared filesystem storage class.

Examples that usually work:
- EFS
- NFS
- CephFS
- Azure Files

Examples that usually do not work for shared multi-pod file access:
- AWS EBS `gp2-csi`
- AWS EBS `gp3-csi`

If the cluster only has `ReadWriteOnce` block storage, use fallback mode and keep the app at a single replica.

## Files That Matter Here

- [openshift/redeploy-from-scratch.sh](/Users/sarai/Documents/codex_workspace/openshift/redeploy-from-scratch.sh)
- [openshift/deployment-postgres.yaml](/Users/sarai/Documents/codex_workspace/openshift/deployment-postgres.yaml)
- [openshift/deployment-postgres-fallback.yaml](/Users/sarai/Documents/codex_workspace/openshift/deployment-postgres-fallback.yaml)
- [openshift/generation-worker-deployment.yaml](/Users/sarai/Documents/codex_workspace/openshift/generation-worker-deployment.yaml)
- [openshift/admit-card-pvc.yaml](/Users/sarai/Documents/codex_workspace/openshift/admit-card-pvc.yaml)
- [openshift/hpa.yaml](/Users/sarai/Documents/codex_workspace/openshift/hpa.yaml)
- [openshift/hpa-worker.yaml](/Users/sarai/Documents/codex_workspace/openshift/hpa-worker.yaml)
- [openshift/load-test-pod.yaml](/Users/sarai/Documents/codex_workspace/openshift/load-test-pod.yaml)
- [openshift/benchmark-replicas.sh](/Users/sarai/Documents/codex_workspace/openshift/benchmark-replicas.sh)
