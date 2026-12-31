FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pillow \
    && useradd -m -u 1000 -s /bin/sh base

WORKDIR /app
COPY gateway.py /app/gateway.py

CMD ["python3", "-u", "/app/gateway.py"]
