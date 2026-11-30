import socket
import docker
from flask import Flask, jsonify, request

app = Flask(__name__)
client = docker.from_env()


@app.route("/")
def list_containers():
    containers = [
        {
            "id": c.short_id,
            "name": c.name,
            "image": c.image.tags[0] if c.image.tags else c.image.short_id,
            "status": c.status,
        }
        for c in client.containers.list()
    ]
    return jsonify(
        served_by=socket.gethostname(),
        source_ip=request.headers.get("X-Real-IP", request.remote_addr),
        forwarded_for=request.headers.get("X-Forwarded-For"),
        running_containers=len(containers),
        containers=containers,
    )


@app.route("/health")
def health():
    return jsonify(status="ok")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)