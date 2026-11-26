FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi; \
    npm ci
COPY frontend/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.12-slim AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv export --locked --no-dev --no-emit-project --format requirements.txt \
    --no-header --output-file /tmp/requirements.lock
RUN python -m venv /opt/venv
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then \
        /opt/venv/bin/python -m pip install --cert /run/secrets/build_ca \
            --require-hashes --no-cache-dir -r /tmp/requirements.lock; \
    else \
        /opt/venv/bin/python -m pip install --require-hashes --no-cache-dir \
            -r /tmp/requirements.lock; \
    fi

FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH=/app/src \
    DATABASE_PATH=/data/monitor.db
COPY --from=dependencies /opt/venv /opt/venv
COPY src/ ./src/
RUN \
    groupadd --system monitor && useradd --system --gid monitor --uid 10001 monitor && \
    mkdir -p /data && chown monitor:monitor /data
COPY --from=frontend /app/frontend/dist/ /app/frontend/dist/
USER monitor
EXPOSE 8000
CMD ["uvicorn", "huawei_monitor.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
