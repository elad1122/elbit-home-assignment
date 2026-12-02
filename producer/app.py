import json
import logging
import os
import socket

import pika
from flask import Flask, jsonify, request

AMQP_URL = os.environ["AMQP_URL"]
QUEUE = os.environ.get("QUEUE_NAME", "tasks")
MAX_COUNT = 10000
HOSTNAME = socket.gethostname()

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# One AMQP connection + channel per gunicorn worker process, opened lazily on the
# first request (nothing blocks at import time, so worker boot can never hit
# gunicorn's 30s timeout). Sync workers handle one request at a time, so sharing
# them inside a process is safe even though pika is not thread-safe.
_conn = None
_channel = None


def _connect():
    global _conn, _channel
    params = pika.URLParameters(AMQP_URL)
    params.connection_attempts = 3
    params.retry_delay = 1
    params.socket_timeout = 5
    params.blocked_connection_timeout = 10
    _conn = pika.BlockingConnection(params)
    _channel = _conn.channel()
    # Idempotent: also re-creates the queue if RabbitMQ lost it
    _channel.queue_declare(queue=QUEUE, durable=True)
    log.info("Connected to RabbitMQ, queue '%s'", QUEUE)


def _reset():
    global _conn, _channel
    try:
        if _conn is not None and _conn.is_open:
            _conn.close()
    except pika.exceptions.AMQPError:
        pass
    _conn = _channel = None


def with_channel(fn):
    """Run fn(channel), reconnecting once if the connection went stale.

    An idle BlockingConnection can be dropped by the broker (missed heartbeats)
    or by a RabbitMQ restart; the first call after that fails and is retried
    on a fresh connection.
    """
    for attempt in (1, 2):
        try:
            if _channel is None or _channel.is_closed or _conn.is_closed:
                _connect()
            return fn(_channel)
        except pika.exceptions.AMQPError:
            _reset()
            if attempt == 2:
                raise
            log.warning("RabbitMQ connection lost, reconnecting")


def parse_count():
    raw = request.args.get("count", "1")
    if not raw.isdigit() or not 1 <= int(raw) <= MAX_COUNT:
        return None
    return int(raw)


@app.route("/publish", methods=["POST"])
def publish():
    count = parse_count()
    if count is None:
        return jsonify(error=f"count must be an integer between 1 and {MAX_COUNT}"), 400

    def _publish(ch):
        for i in range(count):
            ch.basic_publish(
                exchange="",
                routing_key=QUEUE,
                body=json.dumps({"id": i, "producer": HOSTNAME}),
                properties=pika.BasicProperties(delivery_mode=2),  # persistent
            )

    try:
        with_channel(_publish)
    except pika.exceptions.AMQPError:
        log.exception("Publish failed")
        return jsonify(error="queue unavailable"), 503
    return jsonify(published=count, queue=QUEUE, producer=HOSTNAME)


@app.route("/stats")
def stats():
    try:
        q = with_channel(lambda ch: ch.queue_declare(queue=QUEUE, durable=True, passive=True))
    except pika.exceptions.AMQPError:
        log.exception("Stats failed")
        return jsonify(error="queue unavailable"), 503
    return jsonify(queue=QUEUE, messages_waiting=q.method.message_count,
                   consumers=q.method.consumer_count)


@app.route("/ready")
def ready():
    """Readiness: RabbitMQ is reachable and the queue exists (declared if missing).

    Polling this every few seconds also keeps the worker's connection alive.
    """
    try:
        with_channel(lambda ch: ch.queue_declare(queue=QUEUE, durable=True))
    except pika.exceptions.AMQPError:
        return jsonify(status="not ready", rabbitmq="unreachable"), 503
    return jsonify(status="ready", rabbitmq="reachable")


@app.route("/health")
def health():
    """Liveness: the process is up. Does not depend on RabbitMQ on purpose."""
    return jsonify(status="ok")
