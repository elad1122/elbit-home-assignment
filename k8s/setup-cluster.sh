#!/usr/bin/env bash
set -euo pipefail

KEDA_VERSION="2.17.2"

minikube start --driver=docker --cpus=2 --memory=4096
minikube addons enable metrics-server

helm repo add kedacore https://kedacore.github.io/charts
helm repo update
helm upgrade --install keda kedacore/keda \
  --namespace keda --create-namespace \
  --version "$KEDA_VERSION" --wait

kubectl apply -f "$(dirname "$0")/rabbitmq.yaml"
kubectl rollout status deployment/rabbitmq --timeout=180s

echo "Cluster ready"
