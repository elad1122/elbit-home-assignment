import json
import os
import socket
import time

import pika
from flask import Flask, jsonify, request

AMQP_URL = os.environ["AMQP_URL"]
QUEUE = os.environ.get("QUEUE_NAME", "tasks")

app = Flask(__name__)


def open_channel():
    conn = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    ch = conn.channel()
    ch.queue_declare(queue=QUEUE, durable=True)
    return conn, ch


def wait_for_rabbitmq(retries=30):
    for i in range(retries):
        try:
            conn, _ = open_channel()  # also creates the queue
            conn.close()
            return
        except pika.exceptions.AMQPConnectionError:
            print(f"RabbitMQ not ready ({i + 1}/{retries})", flush=True)
            time.sleep(3)
    raise RuntimeError("RabbitMQ unreachable")


wait_for_rabbitmq()


@app.route("/publish", methods=["GET", "POST"])
def publish():
    count = min(int(request.args.get("count", 1)), 10000)
    conn, ch = open_channel()
    try:
        for i in range(count):
            ch.basic_publish(
                exchange="",
                routing_key=QUEUE,
                body=json.dumps({"id": i, "producer": socket.gethostname()}),
                properties=pika.BasicProperties(delivery_mode=2),  # persistent
            )
    finally:
        conn.close()
    return jsonify(published=count, queue=QUEUE, producer=socket.gethostname())


@app.route("/stats")
def stats():
    conn, ch = open_channel()
    try:
        q = ch.queue_declare(queue=QUEUE, durable=True, passive=True)
        return jsonify(queue=QUEUE, messages_waiting=q.method.message_count,
                       consumers=q.method.consumer_count)
    finally:
        conn.close()


@app.route("/health")
def health():
    return jsonify(status="ok")