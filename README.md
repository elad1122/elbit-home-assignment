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
    ├── setup-cluster.sh  # minikube + metrics-server + KEDA + RabbitMQ
    ├── rabbitmq/         # RabbitMQ Secret, Deployment, Service
    ├── producer/         # producer Deployment + Service
    ├── consumer/         # consumer Deployment
    └── keda/             # TriggerAuthentication + ScaledObjects
```

## Image tagging
No `latest` tags. Jenkins images are tagged with the **git short SHA** of the commit
they were built from (e.g. `elad1122/flask-app:a1b2c3d`), so every image is traceable to its code.
Job 3 resolves the same SHA and runs exactly those images (or a tag passed via `IMAGE_TAG`).
K8s app images use semantic versions (`elad1122/queue-producer:1.0.0`, `elad1122/queue-consumer:1.0.0`).

## Jenkins (items 1–3)
A single seed job runs `jenkins/jobs.groovy` (Job DSL) and creates:
- **1-build-flask-app** – builds `elad1122/flask-app:<sha>` and pushes to Docker Hub
- **2-build-nginx-proxy** – builds `elad1122/nginx-proxy:<sha>` (default Nginx image, modified to
  run as non-root + custom proxy config) and pushes
- **3-run-and-verify** – runs both containers on a private Docker network, exposes Nginx
  **only on 127.0.0.1:8081**, sends a request and verifies the response (including the injected source IP)

### Runtime architecture (job 3)
```
                     app-net
 127.0.0.1:8081 ┌────────────┐    ┌────────────┐
 ──────────────►│nginx-proxy │───►│ flask-app  │───► /var/run/docker.sock (local Docker engine)
                │ uid 101    │    │ uid 10001  │
                └────────────┘    └────────────┘
```

### Jenkins setup
1. Jenkins on Ubuntu (WSL2) with Docker; plugins: Job DSL, Pipeline, Git, Docker Pipeline, Credentials Binding
2. Credential `dockerhub-creds` (Docker Hub username + access token)
3. Freestyle job `seed-job` → Git: this repo → *Process Job DSLs* → `jenkins/jobs.groovy`
4. Run `seed-job`, then jobs 1 → 2 → 3

## Kubernetes + KEDA (item 4)
- **Cluster:** minikube (manifests are generic and work on any K8s cluster)
- **Queue (3rd party):** RabbitMQ
- **Application:** `producer` (Flask API publishing to queue `tasks`) and `consumer` (worker)
- **KEDA on both:**
  - `consumer` → RabbitMQ queue-length trigger, **0–10 pods** (scale to zero when idle)
  - `producer` → CPU trigger, **1–5 pods** (CPU triggers cannot scale to zero)
- KEDA creates and manages an HPA for each ScaledObject (`kubectl get hpa`)

### Run
```bash
./k8s/setup-cluster.sh
kubectl apply -f k8s/producer/deployment.yaml -f k8s/consumer/deployment.yaml
kubectl apply -f k8s/keda/

kubectl port-forward svc/producer 5000:5000 &
curl "localhost:5000/publish?count=200"   # fill the queue
curl localhost:5000/stats                 # watch it drain
kubectl get pods -w                       # consumers scale 0 → 10 → 0
```

### Producer CPU scaling
```bash
kubectl run load --rm -it --image=busybox --restart=Never -- \
  sh -c 'while true; do wget -qO- "http://producer:5000/publish?count=50" >/dev/null; done'
kubectl get hpa -w
```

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
- **Secrets:** the RabbitMQ credentials in the YAML are demo values; in production they would come from a
  secret manager.