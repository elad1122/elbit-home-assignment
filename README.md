# Elbit DevOps Home Assignment

## Repository structure
```
├── app/                     # Flask app: lists running Docker containers (item 1)
├── nginx/                   # Nginx reverse proxy → Flask, injects the source IP (item 2)
├── jenkins/
│   ├── jobs.groovy          # Job DSL seed script – creates all jobs
│   ├── Jenkinsfile.ci       # 0-ci-pipeline: polls main, builds all images in parallel from one commit, then runs job 3
│   ├── Jenkinsfile.build    # Generic lint → build → scan → push pipeline (jobs 1, 2, 4, 5)
│   ├── Jenkinsfile.run      # Job 3: run both containers, expose on localhost only, verify
│   └── setup-agent.sh       # Build agent on the same machine (own user, systemd service)
├── producer/                # K8s app: Flask API that publishes to RabbitMQ (item 4)
├── consumer/                # K8s app: worker that consumes from RabbitMQ (item 4)
├── k8s/
│   ├── setup-cluster.sh     # ONE command for all of item 4 (cluster, KEDA, secret, apps, scalers)
│   ├── network-policies.yaml
│   ├── rabbitmq/            # RabbitMQ StatefulSet + PVC + Services
│   ├── producer/            # producer Deployment + Service
│   ├── consumer/            # consumer Deployment
│   └── keda/                # TriggerAuthentication + ScaledObjects
├── .gitleaks.toml           # secret-scanning rules
└── .pre-commit-config.yaml  # runs gitleaks on every commit
```

## Prerequisites
- Windows 11 + WSL2 (Ubuntu) with Docker Desktop (WSL integration enabled) – **Docker Desktop must be running**
- In Ubuntu: `kubectl`, `helm`, `minikube`, `curl`, `python3`, `openssl`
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

sudo cat /var/lib/jenkins/secrets/initialAdminPassword
```
Then in the Jenkins UI:
1. **Install suggested plugins** + **Job DSL** and **Timestamper**
   (the `timestamps()` option in the pipelines needs Timestamper)
2. **Manage Jenkins → Credentials → Add**: *Username with password*, ID `dockerhub-creds`
   (Docker Hub username + access token)
3. Set up the build agent (next section)
4. **New Item → Freestyle project** `seed-job`
   - Source Code Management: Git → this repo, branch `*/main`
   - Build step: **Process Job DSLs** → *Look on Filesystem* → `jenkins/jobs.groovy`
5. Run `seed-job` (approve the script under *Manage Jenkins → In-process Script Approval* if asked)
6. Run **0-ci-pipeline** (after that it runs automatically: it polls `main` every 5 minutes)

### Build agent (no builds on the controller)
Every pipeline runs on an agent with the label **`docker`**; the controller runs no builds.
The controller keeps no Docker access, so a compromised build cannot take over Jenkins itself
(its credentials, job configs and secrets).

No extra VM is needed: the agent runs on the same machine, under its own Linux user.

1. **Manage Jenkins → Nodes → New Node** `docker-agent-1`, *Permanent Agent*:
   label `docker`, 2 executors, remote root `/home/jenkins-agent/agent`,
   *Launch agent by connecting it to the controller*.
2. **Manage Jenkins → Nodes → Built-In Node → Configure**: *Number of executors* = **0**
   (the seed job then also runs on the agent).
3. In WSL, from the repo root:
   ```bash
   sudo ./jenkins/setup-agent.sh
   ```
   It creates the `jenkins-agent` user, gives **it** the `docker` group, removes `jenkins` (the
   controller) from that group, and runs the agent as a systemd service (`jenkins-agent`). It asks for
   the secret shown on the node's page (hidden input) and keeps it only in
   `/home/jenkins-agent/.agent-secret` (mode 600), never in git.

`0-ci-pipeline` has no top-level agent (`agent none`): it takes an agent only for a moment to
resolve the commit, and does not hold an executor while it waits for the four parallel builds,
so it cannot deadlock a small agent.

The agent's `docker` group is still root-equivalent **on the agent**; with the agent on the same
machine, that is also the controller's host, so here the separation is architectural (builds outside
the controller's process, user and home directory) rather than a hard security boundary. In production the agents would
be ephemeral (a fresh VM or Kubernetes pod per build) and images would be built without a Docker
daemon (Kaniko / BuildKit rootless).

### Jobs created by the seed job
| Job | Jenkinsfile | What it does |
|---|---|---|
| **0-ci-pipeline** | `Jenkinsfile.ci` | Entry point. Polls `main`, resolves the commit once, runs jobs 1, 2, 4, 5 **in parallel** on that commit, then job 3 with the resulting tag |
| **1-build-flask-app** | `Jenkinsfile.build` | hadolint → build → Trivy scan → push `<repo>/flask-app:<sha>` |
| **2-build-nginx-proxy** | `Jenkinsfile.build` | Same for `<repo>/nginx-proxy:<sha>` (default Nginx image, modified to run as non-root + proxy config) |
| **3-run-and-verify** | `Jenkinsfile.run` | Runs socket-proxy + Flask + Nginx on a private network, exposes Nginx **only on 127.0.0.1**, sends a request and verifies it |
| **4-build-queue-producer** | `Jenkinsfile.build` | Same for the K8s producer image |
| **5-build-queue-consumer** | `Jenkinsfile.build` | Same for the K8s consumer image |

Jobs 1, 2, 4 and 5 are the same generic pipeline with different parameters
(`IMAGE_NAME`, `CONTEXT_DIR`), so there is one Jenkinsfile to maintain. The Docker Hub
user is set once, in `jenkins/jobs.groovy` (`dockerhubRepo`), and passed to every job as
`DOCKERHUB_REPO`.

Every pipeline has a timeout, timestamps, build-log rotation and `disableConcurrentBuilds()`.

**Build pipeline stages** (`Jenkinsfile.build`):
1. **Lint** – `hadolint` on the Dockerfile (fails on warnings)
2. **Build** – image labelled with the git revision and source URL
3. **Security scan** – `trivy image --severity CRITICAL --ignore-unfixed --exit-code 1`
   (fails on critical vulnerabilities that already have a fix)
4. **Push** – `docker login --password-stdin` into a **per-build** `DOCKER_CONFIG`
   directory, so parallel jobs never share or overwrite each other's Docker Hub login

**One commit per CI run:** 0-ci-pipeline reads the HEAD of `main` once and passes it as
`COMMIT_SHA` to jobs 1, 2, 4 and 5, which check out exactly that commit. All four images therefore
get the same tag, even if a new commit is pushed while the run is in progress, and 0-ci-pipeline
fails if any job reports a different tag. Run by hand with `COMMIT_SHA` empty, a build job builds the
HEAD of `main`.

**Job 3 parameters:** `IMAGE_TAG` (filled in by 0-ci-pipeline; when running job 3 by hand, copy it
from the description of the last 0-ci-pipeline build), `KEEP_RUNNING` (leave the
containers up for a demo; the URL is printed in the log).

Job 3 uses per-build container/network names (suffix `BUILD_NUMBER`) and lets Docker choose a
free port on `127.0.0.1`, so a leftover demo run never collides with a new one. Containers from
earlier runs are found by label and removed at the start of the next run.

### Runtime architecture (job 3)
```
                              app-net-<build>
 127.0.0.1:<port> ┌─────────────┐   ┌─────────────┐   ┌──────────────┐
 ────────────────►│ nginx-proxy │──►│  flask-app  │──►│ docker-proxy │──► /var/run/docker.sock
                  │  uid 101    │   │  uid 10001  │   │ GET /containers/* only
                  └─────────────┘   └─────────────┘   └──────────────┘
   adds X-Source-IP / X-Real-IP /
   X-Forwarded-For headers
```

### What job 3 verifies
- Nginx is published on `127.0.0.1` only, and the Flask app and socket proxy publish no ports
- The response comes through Nginx and contains a non-empty `source_ip`. The Flask app reads
  it **only** from the `X-Source-IP` header that Nginx injects (no fallback), so the check fails
  if the header is missing
- `running_containers >= 2` (the Flask app really talks to the Docker engine)

### Image tagging
No `latest` tags. Images are tagged with the **git short SHA** of the commit they were built from
(e.g. `elad1122/flask-app:a1b2c3d`), so every image is traceable to its code. The build jobs
have an optional `VERSION` parameter that also pushes a semver tag (e.g. `1.1.0`).

---

## Part 2 – Kubernetes + KEDA (item 4)
- **Cluster:** minikube with the **Calico** CNI (needed to enforce NetworkPolicies)
- **Namespace:** `default` (the manifests are applied with plain `kubectl apply` by `setup-cluster.sh`)
- **Queue (3rd party):** RabbitMQ, as a StatefulSet with a 1Gi PVC (durable queues survive restarts)
- **Applications:** `producer` (Flask API publishing to queue `tasks`) and `consumer` (worker)
- **KEDA on both:**
  - `consumer` → RabbitMQ queue-length trigger, **0–10 pods** (1 pod per 5 waiting messages, scale to zero when idle)
  - `producer` → CPU trigger, **1–5 pods** (CPU triggers cannot scale to zero)
- KEDA creates and manages an HPA for each ScaledObject (`kubectl get hpa`).
  The Deployments have no `replicas:` field, so `kubectl apply` never fights the autoscaler.

### Setup – one command
```bash
# Images built by Jenkins for a commit (tag printed at the end of 0-ci-pipeline):
IMAGE_TAG=<git-sha> ./k8s/setup-cluster.sh

# Or the semver images written in the Deployment manifests (build them once with VERSION=1.1.0 in jobs 4 and 5):
./k8s/setup-cluster.sh
```
The script is idempotent. It:
1. starts minikube with Calico (or reuses a running cluster) and enables metrics-server
2. installs KEDA (pinned chart version) with Helm
3. **generates** the `rabbitmq-secret` (random password, created only if missing)
4. applies RabbitMQ, producer, consumer, the KEDA scalers and NetworkPolicies with `kubectl apply`
   (in that order, in the `default` namespace), and waits for them

Optional variables: `IMAGE_TAG` and `DOCKERHUB_REPO` override the image tag/repository written in
`k8s/producer/deployment.yaml` and `k8s/consumer/deployment.yaml`.

### Manual setup (what the script does, step by step)
```bash
minikube start --driver=docker --cpus=2 --memory=4096 --cni=calico
minikube addons enable metrics-server

helm repo add kedacore https://kedacore.github.io/charts
helm repo update
helm upgrade --install keda kedacore/keda --namespace keda --create-namespace --version 2.17.2 --wait

RABBIT_USER=app
RABBIT_PASS=$(openssl rand -hex 16)
kubectl create secret generic rabbitmq-secret \
  --from-literal=RABBITMQ_DEFAULT_USER="$RABBIT_USER" \
  --from-literal=RABBITMQ_DEFAULT_PASS="$RABBIT_PASS" \
  --from-literal=host="amqp://${RABBIT_USER}:${RABBIT_PASS}@rabbitmq.default.svc.cluster.local:5672/"

kubectl apply -f k8s/rabbitmq/rabbitmq.yaml
kubectl rollout status statefulset/rabbitmq --timeout=300s
kubectl apply -f k8s/producer/deployment.yaml -f k8s/consumer/deployment.yaml
kubectl apply -f k8s/keda/
kubectl apply -f k8s/network-policies.yaml
kubectl get scaledobject      # both should be READY=True
```

The secret has three keys: `RABBITMQ_DEFAULT_USER` and `RABBITMQ_DEFAULT_PASS` (used by RabbitMQ)
and `host` (AMQP URL used by the producer, the consumer and KEDA). The URL uses the full name
`rabbitmq.default.svc.cluster.local` because the KEDA operator runs in the `keda` namespace.

To read the generated password (e.g. for the RabbitMQ UI):
```bash
kubectl get secret rabbitmq-secret -o jsonpath='{.data.RABBITMQ_DEFAULT_PASS}' | base64 -d; echo
```

### Health checks
| Workload | Readiness | Liveness |
|---|---|---|
| producer | `GET /ready` – RabbitMQ reachable, queue exists (declared if missing) | `GET /health` – process alive (does **not** depend on RabbitMQ, so a broker outage never causes a restart loop) |
| consumer | – (no traffic to it) | `/tmp/heartbeat` touched every 5s by the main loop; stale for 60s → restart |
| rabbitmq | `rabbitmq-diagnostics check_port_connectivity` | `rabbitmq-diagnostics ping` |

The consumer handles **SIGTERM** (sent when KEDA scales it down): it finishes and acks the current
message, cancels the subscription (prefetched messages go back to the queue) and closes the connection.

### Demo – queue-based scaling (consumer)
```bash
kubectl port-forward svc/producer 5000:5000 &
curl -X POST "localhost:5000/publish?count=200"   # fill the queue
curl localhost:5000/stats                          # watch it drain
kubectl get pods -w                       # consumers scale 0 → 10 → 0
```
`/publish` is POST-only and `count` must be an integer between 1 and 10000 (otherwise HTTP 400).

### Demo – CPU-based scaling (producer)
```bash
kubectl run load --rm -it --image=busybox:1.36 --restart=Never -- \
  sh -c 'while true; do wget -qO- --post-data="" "http://producer:5000/publish?count=50" >/dev/null; done'
kubectl get hpa -w                        # producer scales 1 → 5, back to 1 after Ctrl+C
```

### Demo – persistence
```bash
curl localhost:5000/stats                          # note messages_waiting
kubectl delete pod rabbitmq-0             # StatefulSet recreates it with the same PVC
curl localhost:5000/stats                          # same queue, same durable messages
```

### RabbitMQ management UI (optional)
```bash
kubectl port-forward svc/rabbitmq 15672:15672
# http://localhost:15672  – user: app, password: see command above
```

---

## Security
- **Non-root containers:** Flask/producer/consumer run as uid 10001, Nginx as uid 101, RabbitMQ as uid 999.
  App containers run with a read-only root filesystem, all Linux capabilities dropped and `no-new-privileges`.
- **Docker socket access:** the Flask app does **not** mount `docker.sock`. Job 3 runs
  [`tecnativa/docker-socket-proxy`](https://github.com/Tecnativa/docker-socket-proxy) with only
  `CONTAINERS=1` enabled: `GET /containers/...` is allowed, and every write (`POST`, `DELETE`, exec, ...)
  returns 403. The Flask app reaches it with `DOCKER_HOST=tcp://docker-proxy:2375` inside the private
  network; the proxy publishes no port.
  - **The proxy is the security boundary, not the `:ro` mount.** A read-only bind mount only stops the
    socket *file* from being changed or deleted; a process can still connect to it and send any Docker API
    call (including `docker run --privileged`, i.e. root on the host). Only the proxy container gets the
    socket, and only its request filtering limits what can be done through it.
  - **Known limitation:** `CONTAINERS=1` allows every `GET` under `/containers`, not just the list the app
    needs (`/containers/json`). That includes inspect (`/containers/{id}/json`, which shows the
    environment variables of every container on the host), `/logs`, and `/archive` / `/export`
    (reading files from other containers). Only the Flask container can reach the proxy, and the app does
    not turn user input into Docker API calls, so this is exposed only if the Flask container itself is
    compromised. In production a stricter proxy rule would allow only `GET /containers/json` and return 403
    for everything else.
- **Jenkins and Docker:** builds run only on the `docker`-labelled agent; the controller has 0 executors
  and no Docker access. The agent user is in the `docker` group (root-equivalent on the agent); in
  production the agents would be ephemeral (VMs/pods per build) using Kaniko or rootless BuildKit.
- **Network exposure:** only Nginx is published, and only on `127.0.0.1`. In K8s, NetworkPolicies deny all
  ingress by default; RabbitMQ AMQP accepts only the producer, the consumer and the KEDA operator.
  (Calico enforces them. The default minikube CNI, kindnet, ignores NetworkPolicies.)
  Because everything runs in the `default` namespace, the default-deny policy applies to **every** pod
  there; in production the app would get its own namespace so the policies are scoped to it.
- **Supply chain:** base images are pinned by digest; every image is linted (hadolint) and scanned (Trivy)
  before it is pushed.
- **Secrets:** no credentials are stored in git. The Docker Hub token lives in Jenkins Credentials, and the
  RabbitMQ password is generated at setup time and stored only as a Kubernetes Secret. In production the
  Secret would be encrypted/managed (e.g. Sealed Secrets or a secret manager) and access restricted with RBAC.
  - **Note:** an early commit (`dd31a74`, file removed in `c1d7736`) contained a hardcoded demo
    password in a Secret manifest. It was never used outside a local minikube and is no longer valid
    (the password is now random per cluster). The history was rewritten with `git filter-repo
    --replace-text`, so the value now reads `REDACTED` in every commit.
  - To prevent this from happening again, commits are scanned with **gitleaks** (`.gitleaks.toml` adds rules
    for AMQP URLs and RabbitMQ passwords, which the default rules miss):
    ```bash
    pip install pre-commit && pre-commit install          # scan every commit
    docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:v8.21.2 git /repo --config /repo/.gitleaks.toml   # scan history
    ```
