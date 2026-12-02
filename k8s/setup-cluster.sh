#!/usr/bin/env bash
# Sets up the local K8s cluster: minikube + metrics-server + KEDA + RabbitMQ
set -euo pipefail

KEDA_VERSION="2.17.2"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

minikube start --driver=docker --cpus=2 --memory=4096
minikube addons enable metrics-server

helm repo add kedacore https://kedacore.github.io/charts
helm repo update
helm upgrade --install keda kedacore/keda \
  --namespace keda --create-namespace \
  --version "$KEDA_VERSION" --wait

kubectl apply -f "$SCRIPT_DIR/rabbitmq/rabbitmq.yaml"
kubectl rollout status deployment/rabbitmq --timeout=180s

echo "Cluster ready"