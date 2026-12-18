ARG PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.13-slim-bookworm
FROM ${PYTHON_IMAGE}

ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL}

RUN apt-get update && apt-get install -y --no-install-recommends \
        libcairo2 \
        libpango-1.0-0 \
        libpangocairo-1.0-0 \
        libgdk-pixbuf-2.0-0 \
        shared-mime-info \
        fonts-dejavu-core \
        postgresql-client \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

ARG PGDG_MIRROR=https://apt.postgresql.org/pub/repos/apt
RUN install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL "${PGDG_MIRROR}/ACCC4CF8.asc" -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] ${PGDG_MIRROR} bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/pgdg.list -o Dir::Etc::sourceparts=- \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*

COPY app ./app
COPY migrations ./migrations
COPY scripts ./scripts
RUN chmod +x /srv/app/scripts/*.sh \
    && mkdir -p /data/cases /data/guides /data/exports /data/backups \
    && useradd -r -u 10001 appuser \
    && chown -R appuser:appuser /srv/app /data

USER appuser
ENV XDG_CACHE_HOME=/tmp/.cache

EXPOSE 8000

ENTRYPOINT ["/srv/app/scripts/entrypoint.sh"]
CMD ["web"]
