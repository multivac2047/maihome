# One Python image for every Python service: portal-api, rails, etl, jobs.
# Build context is the repository root (see compose.yaml), so portal/ and
# scripts/ are copied from Git, never from a host path.

FROM python:3.10.12-slim-bookworm@sha256:4d440b214e447deddc0a94de23a3d97d28dfafdf125a8b4bb8073381510c9ee2 AS build
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
COPY deploy/python/requirements.lock /tmp/requirements.lock
RUN /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.lock

# Bake the guardrail embedding model into the image. The live unit keeps it in
# portal/var/fastembed (gitignored); without it a cold start needs a 328MB
# HuggingFace download, and the rails build their index at startup.
ENV FASTEMBED_CACHE_PATH=/opt/fastembed
RUN /opt/venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"

FROM python:3.10.12-slim-bookworm@sha256:4d440b214e447deddc0a94de23a3d97d28dfafdf125a8b4bb8073381510c9ee2
# postgresql-client-16 must match the server major; Debian bookworm ships 15,
# whose pg_dump refuses a 16 server. gnupg serves the jobs service.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg tini tzdata \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client-16 \
 && rm -rf /var/lib/apt/lists/*

# Scheduler for the jobs service. Debian cron fires nothing inside a container
# without syslog/PAM plumbing (found in rehearsal 2026-10-26); supercronic is
# built for containers: keeps the environment, logs every run to stdout.
# SHA1 matches the release notes of v0.2.49; SHA256 computed from that file.
RUN curl -fsSLo /usr/local/bin/supercronic https://github.com/aptible/supercronic/releases/download/v0.2.49/supercronic-linux-amd64 \
 && echo "a53ae236602c7338aba3fbaff40bda6300eae3b9fedb8261eb06cfe3724430c1  /usr/local/bin/supercronic" | sha256sum -c - \
 && chmod 0755 /usr/local/bin/supercronic

COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/fastembed /opt/fastembed
ENV PATH=/opt/venv/bin:$PATH \
    FASTEMBED_CACHE_PATH=/opt/fastembed \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY portal /app/portal
COPY scripts /app/scripts
COPY deploy/jobs /app/jobs

# The ops scripts hardcode /usr/bin/python3, `docker exec maihome-postgres ...`,
# `sudo` and paths under /data/maihomestorage/maihome. The shims below let the
# unchanged scripts run here, so the live server and this image share one copy.
RUN ln -sf /opt/venv/bin/python /usr/bin/python3 \
 && install -m 0755 /app/jobs/docker-shim /usr/local/bin/docker \
 && install -m 0755 /app/jobs/sudo-shim /usr/local/bin/sudo \
 && mkdir -p /data/maihomestorage/maihome \
 && ln -s /app/scripts /data/maihomestorage/maihome/scripts \
 && ln -s /app/portal /data/maihomestorage/maihome/portal \
 && ln -s archive/data /data/maihomestorage/maihome/data \
 && ln -s archive/exports /data/maihomestorage/maihome/exports

WORKDIR /app/portal
ENTRYPOINT ["/usr/bin/tini", "--"]
