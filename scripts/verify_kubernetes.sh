#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
image=${1:-nvda-kubernetes:offline}
cluster="nvda-bonus-$$"
work=$(mktemp -d)
export KUBECONFIG="$work/kubeconfig"
cleanup() {
    kind delete cluster --name "$cluster" >&2
    rm -f "$KUBECONFIG"
    rmdir "$work"
}
trap cleanup EXIT

kind create cluster --name "$cluster" --image kindest/node:v1.36.1@sha256:3489c7674813ba5d8b1a9977baea8a6e553784dab7b84759d1014dbd78f7ebd5 --wait 120s
if [ "$image" != nvda-kubernetes:offline ]; then
    docker tag "$image" nvda-kubernetes:offline
fi
kind load docker-image nvda-kubernetes:offline --name "$cluster"
kubectl apply -f deploy/kubernetes/offline.yaml

check_replicas() {
    local replicas=$1 ready_count=0
    kubectl rollout status deployment/nvda-offline --timeout=180s
    # EndpointSlice updates are asynchronous. Wait for the Service to route to every ready pod.
    for attempt in {1..20}; do
        ready_count=$(kubectl get endpointslice -l kubernetes.io/service-name=nvda-offline -o json |
            jq '[.items[].endpoints[] | select(.conditions.ready == true)] | length')
        [ "$ready_count" -eq "$replicas" ] && break
        sleep 2
    done
    test "$ready_count" -eq "$replicas"
    echo "Deployment available and Service has $ready_count ready endpoints"
    kubectl get pods -l app=nvda-offline
    for pod in $(kubectl get pod -l app=nvda-offline -o name); do
        kubectl exec "$pod" -- python -c '
import json
from urllib.request import urlopen
with urlopen("http://127.0.0.1:8000/ready", timeout=5) as response:
    result = json.load(response)
assert result["ready"] and result["model_version"]
print(json.dumps(result))
'
    done
}

check_replicas 1
kubectl scale deployment/nvda-offline --replicas=3
check_replicas 3
