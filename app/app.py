import logging
import socket

import docker
import requests
from docker.errors import DockerException
from flask import Flask, jsonify, request

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# Errors that mean "the Docker engine (or the socket proxy) is not reachable"
DOCKER_ERRORS = (DockerException, requests.exceptions.RequestException)

_client = None


def docker_client():
    """Create the client lazily, so the app starts even if Docker is not up yet.

    The endpoint comes from DOCKER_HOST (tcp://docker-proxy:2375 in Jenkins job 3),
    falling back to the local unix socket.
    """
    global _client
    if _client is None:
        _client = docker.from_env(timeout=5)
    return _client


@app.route("/")
def list_containers():
    try:
        # sparse=True: a single GET /containers/json call instead of one inspect per container
        running = docker_client().containers.list(sparse=True)
    except DOCKER_ERRORS:
        log.exception("Docker engine is not reachable")
        return jsonify(error="docker engine unavailable"), 503

    containers = [
        {
            "id": c.short_id,
            "name": c.attrs["Names"][0].lstrip("/"),
            "image": c.attrs["Image"],
            "status": c.attrs["Status"],
        }
        for c in running
    ]
    return jsonify(
        served_by=socket.gethostname(),
        # Injected by the Nginx proxy. Deliberately no fallback: if Nginx did not set
        # the header this is null, so job 3 can detect it.
        source_ip=request.headers.get("X-Source-IP"),
        x_real_ip=request.headers.get("X-Real-IP"),
        forwarded_for=request.headers.get("X-Forwarded-For"),
        remote_addr=request.remote_addr,  # the proxy's address, for comparison
        running_containers=len(containers),
        containers=containers,
    )


@app.route("/health")
def health():
    try:
        docker_client().ping()
    except DOCKER_ERRORS:
        log.exception("Health check: Docker engine is not reachable")
        return jsonify(status="degraded", docker="unreachable"), 503
    return jsonify(status="ok", docker="reachable")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
