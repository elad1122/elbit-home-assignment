import os
import socket
import time

import pika

AMQP_URL = os.environ["AMQP_URL"]
QUEUE = os.environ.get("QUEUE_NAME", "tasks")
WORK_SECONDS = float(os.environ.get("WORK_SECONDS", "2"))
HOST = socket.gethostname()


def handle(ch, method, properties, body):
    print(f"[{HOST}] processing {body.decode()}", flush=True)
    time.sleep(WORK_SECONDS)  # simulate slow work
    ch.basic_ack(delivery_tag=method.delivery_tag)


def main():
    while True:
        try:
            conn = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
            ch = conn.channel()
            ch.queue_declare(queue=QUEUE, durable=True)
            ch.basic_qos(prefetch_count=1)  # one message at a time per pod
            ch.basic_consume(queue=QUEUE, on_message_callback=handle)
            print(f"[{HOST}] waiting for messages on '{QUEUE}'", flush=True)
            ch.start_consuming()
        except pika.exceptions.AMQPConnectionError:
            print(f"[{HOST}] RabbitMQ not reachable, retrying in 5s", flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()