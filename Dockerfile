FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN install -d -m 0700 -o 10001 -g 10001 /routes
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --chown=10001:10001 app/dashboard.py app/pairing.py app/routes.py /app/
COPY --chown=10001:10001 app/web/ /app/web/
USER 10001:10001
ENTRYPOINT ["python3"]
