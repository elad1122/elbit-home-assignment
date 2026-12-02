import os
import pathlib
import signal
import socket
import time

import pika

AMQP_URL = os.environ["AMQP_URL"]
QUEUE = os.environ.get("QUEUE_NAME", "tasks")
WORK_SECONDS = float(os.environ.get("WORK_SECONDS", "2"))
HOST = socket.gethostname()

# Touched on every loop iteration; the K8s liveness probe fails if it goes stale.
HEARTBEAT = pathlib.Path("/tmp/heartbeat")
HEARTBEAT_EVERY = 5  # seconds

stopping = False


def on_sigterm(signum, frame):
    # Only set a flag: the main loop finishes the message it is working on,
    # acks it, cancels the consumer and closes the connection cleanly.
    global stopping
    stopping = True
    print(f"[{HOST}] got signal {signum}, finishing current message and exiting", flush=True)


def beat():
    HEARTBEAT.touch()


def consume():
    conn = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    ch = conn.channel()
    ch.queue_declare(queue=QUEUE, durable=True)
    ch.basic_qos(prefetch_count=1)  # one message at a time per pod
    print(f"[{HOST}] waiting for messages on '{QUEUE}'", flush=True)
    try:
        # inactivity_timeout makes the generator yield (None, None, None) when idle,
        # so the loop can keep the heartbeat fresh and react to SIGTERM.
        for method, _props, body in ch.consume(QUEUE, inactivity_timeout=HEARTBEAT_EVERY):
            beat()
            if stopping:
                break
            if method is None:
                continue
            print(f"[{HOST}] processing {body.decode()}", flush=True)
            time.sleep(WORK_SECONDS)  # simulate slow work (finishes even after SIGTERM)
            ch.basic_ack(delivery_tag=method.delivery_tag)
    finally:
        # Unacked/prefetched messages go back to the queue for other consumers
        if ch.is_open:
            ch.cancel()
        if conn.is_open:
            conn.close()


def main():
    signal.signal(signal.SIGTERM, on_sigterm)
    signal.signal(signal.SIGINT, on_sigterm)
    beat()
    while not stopping:
        try:
            consume()
        except pika.exceptions.AMQPConnectionError:
            print(f"[{HOST}] RabbitMQ not reachable, retrying in 5s", flush=True)
            # Keep the heartbeat fresh while waiting: a broker outage is not a
            # reason for Kubernetes to restart this pod.
            for _ in range(5):
                if stopping:
                    break
                beat()
                time.sleep(1)
    print(f"[{HOST}] stopped", flush=True)


if __name__ == "__main__":
    main()
