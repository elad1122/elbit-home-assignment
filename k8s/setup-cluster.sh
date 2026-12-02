#!/usr/bin/env bash
# One command for all of part 4:
#   minikube (Calico CNI) + metrics-server + KEDA + RabbitMQ secret + RabbitMQ + producer + consumer + KEDA scalers
#
# Usage:
#   ./k8s/setup-cluster.sh                         # images set in the Deployment manifests
#   IMAGE_TAG=a1b2c3d ./k8s/setup-cluster.sh       # deploy the images built by Jenkins for commit a1b2c3d
#   DOCKERHUB_REPO=myuser IMAGE_TAG=a1b2c3d ./k8s/setup-cluster.sh
# Safe to re-run: every step is idempotent.
set -euo pipefail

KEDA_VERSION="2.17.2"
NAMESPACE="default"
RABBIT_USER="app"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

log() { echo -e "\n==> $*"; }

# --- 1. Cluster ---------------------------------------------------------------
if minikube status >/dev/null 2>&1; then
  log "minikube is already running (reusing it)"
  if ! kubectl -n kube-system get pods -l k8s-app=calico-node -o name | grep -q .; then
    echo "WARNING: this cluster was not started with Calico, so NetworkPolicies are not enforced."
    echo "         To enforce them: minikube delete && ./k8s/setup-cluster.sh"
  fi
else
  log "Starting minikube with Calico (needed to enforce NetworkPolicies)"
  minikube start --driver=docker --cpus=2 --memory=4096 --cni=calico
fi
minikube addons enable metrics-server   # needed by the producer's CPU trigger

# --- 2. KEDA ------------------------------------------------------------------
log "Installing KEDA ${KEDA_VERSION}"
helm repo add kedacore https://kedacore.github.io/charts --force-update >/dev/null
helm repo update kedacore >/dev/null
helm upgrade --install keda kedacore/keda \
  --namespace keda --create-namespace \
  --version "$KEDA_VERSION" --wait

# --- 3. RabbitMQ secret -------------------------------------------------------
log "Creating the RabbitMQ secret in namespace ${NAMESPACE}"
if kubectl -n "$NAMESPACE" get secret rabbitmq-secret >/dev/null 2>&1; then
  echo "rabbitmq-secret already exists - keeping it (the password is stored in RabbitMQ's volume)"
else
  RABBIT_PASS="$(openssl rand -hex 16)"
  # Fully qualified host: the KEDA operator runs in the "keda" namespace and uses this
  # same URL, so a short name like "rabbitmq" would not resolve from there.
  AMQP_HOST="rabbitmq.${NAMESPACE}.svc.cluster.local"
  kubectl -n "$NAMESPACE" create secret generic rabbitmq-secret \
    --from-literal=RABBITMQ_DEFAULT_USER="$RABBIT_USER" \
    --from-literal=RABBITMQ_DEFAULT_PASS="$RABBIT_PASS" \
    --from-literal=host="amqp://${RABBIT_USER}:${RABBIT_PASS}@${AMQP_HOST}:5672/"
  unset RABBIT_PASS
fi

# --- 4. Apps + KEDA scalers ---------------------------------------------------
log "Deploying RabbitMQ, producer, consumer, KEDA scalers and NetworkPolicies"
MANIFESTS=(
  rabbitmq/rabbitmq.yaml
  producer/deployment.yaml
  consumer/deployment.yaml
  keda/trigger-auth.yaml
  keda/producer-scaledobject.yaml
  keda/consumer-scaledobject.yaml
  network-policies.yaml
)
render() {
  local f
  for f in "${MANIFESTS[@]}"; do
    cat "$SCRIPT_DIR/$f"
    printf '\n---\n'   # newline first, in case a file does not end with one
  done
}
# Optional overrides of the image repository/tag written in the Deployment manifests
override_images() {
  local out
  out="$(cat)"
  if [[ -n "${DOCKERHUB_REPO:-}" ]]; then
    out="$(sed -E "s#(image: )[^/ ]+/(queue-(producer|consumer)):#\1${DOCKERHUB_REPO}/\2:#" <<<"$out")"
  fi
  if [[ -n "${IMAGE_TAG:-}" ]]; then
    out="$(sed -E "s#(image: [^ ]+/queue-(producer|consumer)):[^ ]+#\1:${IMAGE_TAG}#" <<<"$out")"
  fi
  echo "$out"
}
render | override_images | kubectl -n "$NAMESPACE" apply -f -

log "Waiting for workloads"
kubectl -n "$NAMESPACE" rollout status statefulset/rabbitmq --timeout=300s
kubectl -n "$NAMESPACE" rollout status deployment/producer --timeout=180s
kubectl -n "$NAMESPACE" get scaledobject

log "Cluster ready (namespace: ${NAMESPACE})"
