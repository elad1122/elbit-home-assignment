FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

EXPOSE 5000

# Runs as root so it can read the mounted /var/run/docker.sock
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "app:app"]
