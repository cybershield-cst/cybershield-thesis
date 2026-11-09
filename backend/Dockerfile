# One image for the API (the default command) and the background worker
# (docker-compose.yml runs it with `python -m app.worker`).

# Stage 1: install dependencies into a virtual environment
FROM python:3.12-slim AS build
WORKDIR /build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    binutils \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
# Install application requirements including onnxruntime
RUN pip install -r requirements.txt \
    && pip uninstall -y pip setuptools wheel

# Strip unneeded symbols from all shared libraries (.so)
RUN find /opt/venv -name '*.so*' -exec strip --strip-unneeded {} + 2>/dev/null || true

# Drop static libraries, source files, headers, test suites, docs, and bytecode caches
RUN find /opt/venv \( -name '*.rlib' -o -name '*.a' -o -name '*.c' -o -name '*.h' -o -name '*.cpp' \) -type f -delete \
    && find /opt/venv \( -name '__pycache__' -o -name 'tests' -o -name 'test' -o -name 'doc' -o -name 'docs' \) -type d -prune -exec rm -rf {} + \
    && find /opt/venv \( -name '*.pyc' -o -name '*.pyi' \) -type f -delete \
    && rm -rf /opt/venv/lib/python3.12/site-packages/onnxruntime/transformers \
              /opt/venv/lib/python3.12/site-packages/numpy/f2py

# Stage 2: runtime. Only the venv and the app code; no pip, no build leftovers.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Upgrade base packages to patch OS vulnerabilities, create unprivileged user, and prune package manager caches
RUN apt-get update && apt-get upgrade -y \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin apiuser \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
              /var/cache/apt \
              /usr/local/lib/python3.12/site-packages/pip* \
              /usr/local/bin/pip* \
              /root/.cache

COPY --from=build /opt/venv /opt/venv

WORKDIR /app
COPY app ./app

USER 10001

EXPOSE 8000

# --root-path /api: served under /api by nginx. No per-IP rate limiting is configured in
# this repo (frontend/nginx/default.conf has no limit_req); add it there or in the hosting
# proxy. The API's own limits are per account and per share. Without --proxy-headers,
# request.client.host is nginx's address, not the end user's.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
    "--root-path", "/api"]
