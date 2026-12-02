# Elbit DevOps Home Assignment

## Repository structure
```
├── app/                  # Flask app: lists running Docker containers (item 1)
├── nginx/                # Nginx reverse proxy → Flask, injects source IP (item 2)
├── jenkins/
│   ├── jobs.groovy       # Job DSL seed script – creates the 3 jobs
│   ├── Jenkinsfile.app   # Job 1: build + push Flask image
│   ├── Jenkinsfile.nginx # Job 2: build + push Nginx image
│   └── Jenkinsfile.run   # Job 3: run both, expose on localhost, verify
├── producer/             # K8s app: Flask API that publishes to RabbitMQ (item 4)
├── consumer/             # K8s app: worker that consumes from RabbitMQ (item 4)
└── k8s/
    ├── setup-cluster.sh  # minikube + metrics-server + KEDA + RabbitMQ secret + RabbitMQ
    ├── rabbitmq/         # RabbitMQ Deployment + Service
    ├── producer/         # producer Deployment + Service
    ├── consumer/         # consumer Deployment
    └── keda/             # TriggerAuthentication + ScaledObjects
```

## Prerequisites
- Windows 11 + WSL2 (Ubuntu) with Docker Desktop (WSL integration enabled) – **Docker Desktop must be running**
- `kubectl`, `helm`, `minikube` installed in Ubuntu
- Docker Hub account + access token

---

## Part 1 – Jenkins (items 1–3)

### Jenkins setup (short)
```bash
# Java + Jenkins
sudo apt update && sudo apt install -y fontconfig openjdk-21-jre
sudo wget -O /etc/apt/keyrings/jenkins-keyring.asc \
  https://pkg.jenkins.io/debian-stable/jenkins.io-2026.key
echo "deb [signed-by=/etc/apt/keyrings/jenkins-keyring.asc] https://pkg.jenkins.io/debian-stable binary/" \
  | sudo tee /etc/apt/sources.list.d/jenkins.list > /dev/null
sudo apt update && sudo apt install -y jenkins


sudo usermod -aG docker jenkins
sudo systemctl restart jenkins

sudo cat /var/lib/jenkins/secrets/initialAdminPassword
```
Then in the Jenkins UI:
1. **Install suggested plugins** + **Job DSL** and **Docker Pipeline**
2. **Manage Jenkins → Credentials → Add**: *Username with password*, ID `dockerhub-creds`
   (Docker Hub username + access token)
3. **New Item → Freestyle project** `seed-job`
   - Source Code Management: Git → this repo, branch `*/main`
   - Build step: **Process Job DSLs** → *Look on Filesystem* → `jenkins/jobs.groovy`
4. Run `seed-job` (approve the script under *Manage Jenkins → In-process Script Approval* if asked)
5. Run the generated jobs in order: **1 → 2 → 3**

### Jobs created by the seed job
- **1-build-flask-app** – builds `elad1122/flask-app:<sha>` and pushes to Docker Hub
- **2-build-nginx-proxy** – builds `elad1122/nginx-proxy:<sha>` (default Nginx image, modified to
  run as non-root + custom proxy config) and pushes
- **3-run-and-verify** – runs both containers on a private Docker network, exposes Nginx
  **only on 127.0.0.1:8081**, sends a request and verifies the response (including the injected source IP).
  Parameters: `IMAGE_TAG` (empty = current commit), `KEEP_RUNNING` (leave containers up for a demo)

### Runtime architecture (job 3)
```
                     app-net
 127.0.0.1:8081 ┌────────────┐    ┌────────────┐
 ──────────────►│nginx-proxy │───►│ flask-app  │───► /var/run/docker.sock (local Docker engine)
                │ uid 101    │    │ uid 10001  │
                └────────────┘    └────────────┘
```

### Image tagging
No `latest` tags. Jenkins images are tagged with the **git short SHA** of the commit
they were built from (e.g. `elad1122/flask-app:a1b2c3d`), so every image is traceable to its code.
Job 3 resolves the same SHA and runs exactly those images (or a tag passed via `IMAGE_TAG`).
K8s app images use semantic versions (`elad1122/queue-producer:1.0.0`, `elad1122/queue-consumer:1.0.0`).

---

## Part 2 – Kubernetes + KEDA (item 4)
- **Cluster:** minikube (manifests are generic and work on any K8s cluster)
- **Queue (3rd party):** RabbitMQ
- **Application:** `producer` (Flask API publishing to queue `tasks`) and `consumer` (worker)
- **KEDA on both:**
  - `consumer` → RabbitMQ queue-length trigger, **0–10 pods** (scale to zero when idle)
  - `producer` → CPU trigger, **1–5 pods** (CPU triggers cannot scale to zero)
- KEDA creates and manages an HPA for each ScaledObject (`kubectl get hpa`)

### Option A – automated setup
```bash
./k8s/setup-cluster.sh
```
Starts minikube, enables metrics-server, installs KEDA (pinned version), generates the RabbitMQ
secret and deploys RabbitMQ.

### Option B – manual setup
```bash

minikube start --driver=docker --cpus=2 --memory=4096
minikube addons enable metrics-server


helm repo add kedacore https://kedacore.github.io/charts
helm repo update
helm install keda kedacore/keda --namespace keda --create-namespace --version 2.17.2

# 3. RabbitMQ secret (created in the cluster only)
RABBIT_USER=app
RABBIT_PASS=$(openssl rand -hex 16)
kubectl create secret generic rabbitmq-secret \
  --from-literal=RABBITMQ_DEFAULT_USER="$RABBIT_USER" \
  --from-literal=RABBITMQ_DEFAULT_PASS="$RABBIT_PASS" \
  --from-literal=host="amqp://${RABBIT_USER}:${RABBIT_PASS}@rabbitmq.default.svc.cluster.local:5672/"

kubectl apply -f k8s/rabbitmq/rabbitmq.yaml
kubectl rollout status deployment/rabbitmq --timeout=180s
```
The secret has three keys: `RABBITMQ_DEFAULT_USER` and `RABBITMQ_DEFAULT_PASS` (used by RabbitMQ),
and `host` (AMQP connection string used by the producer, the consumer and KEDA).

To read the generated password (e.g. for the RabbitMQ UI):
```bash
kubectl get secret rabbitmq-secret -o jsonpath='{.data.RABBITMQ_DEFAULT_PASS}' | base64 -d; echo
```

### Deploy the apps and KEDA scalers
```bash
kubectl apply -f k8s/producer/deployment.yaml -f k8s/consumer/deployment.yaml
kubectl apply -f k8s/keda/
kubectl get scaledobject      # both should be READY=True
```

### Demo – queue-based scaling (consumer)
```bash
kubectl port-forward svc/producer 5000:5000 &
curl "localhost:5000/publish?count=200"   # fill the queue
curl localhost:5000/stats                 # watch it drain
kubectl get pods -w                       # consumers scale 0 → 10 → 0
```

### Demo – CPU-based scaling (producer)
```bash
kubectl run load --rm -it --image=busybox --restart=Never -- \
  sh -c 'while true; do wget -qO- "http://producer:5000/publish?count=50" >/dev/null; done'
kubectl get hpa -w                        # producer scales 1 → 5, back to 1 after Ctrl+C
```

### RabbitMQ management UI (optional)
```bash
kubectl port-forward svc/rabbitmq 15672:15672
# http://localhost:15672  – user: app, password: see command above
```

---

## Security
- **Non-root containers:** Flask/producer/consumer run as uid 10001, Nginx as uid 101.
  Containers run with a read-only root filesystem, all Linux capabilities dropped and `no-new-privileges`.
- **Docker socket access:** the Flask app talks to the local Docker engine through `/var/run/docker.sock`
  (as required). Instead of running as root, it joins only the group that owns the socket (`--group-add`).
  Known risk: socket access is effectively root-level control of the Docker host. In production this would be
  limited with a read-only API gateway that allows only `GET /containers`, or rootless Docker.
- **Network exposure:** Flask has no published port; only Nginx is published, and only on `127.0.0.1`.
- **K8s enforcement:** pods set `runAsNonRoot`, `readOnlyRootFilesystem`, `allowPrivilegeEscalation: false`,
  drop all capabilities and use the `RuntimeDefault` seccomp profile.
- **Secrets:** no credentials are stored in git. The Docker Hub token lives in Jenkins Credentials, and the
  RabbitMQ password is generated at setup time and stored only as a Kubernetes Secret. In production the
  Secret would be encrypted/managed (e.g. Sealed Secrets or a secret manager) and access restricted with RBAC.