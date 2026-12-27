FROM python:3.14-slim-bookworm@sha256:4d84f2ac464feeb211ba2fdc3e8766446938404b01ab71b16171404119d20b85
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY review.txt /opt/review.txt
RUN python -m pip install --only-binary=:all: --no-cache-dir --no-deps -r /opt/review.txt && python -m pip check
USER 65534:65534
