# One image for the API (the default command) and the background worker
# (docker-compose.yml runs it with `python -m app.worker`).

# Stage 1: install dependencies into a virtual environment
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TORCH_HOME=/opt/venv/torch_cache
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
# Install lightweight CPU-only PyTorch and application requirements
# Pre-bake Adobe TrustMark model weights inside the virtual environment
RUN mkdir -p /opt/venv/torch_cache \
    && pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r requirements.txt \
    && pip install trustmark "pillow>=13.0.0" "filelock>=4.2.1" \
    && python -c "import trustmark; trustmark.TrustMark(device='cpu', loadRemover=False)" \
    && chmod -R a+rwx /opt/venv/torch_cache \
    && pip uninstall -y pip setuptools wheel  
# Drop what's never used at runtime: bytecode caches (regenerated on demand, and
# PYTHONDONTWRITEBYTECODE is set anyway), packages' own test suites, and type stubs
RUN find /opt/venv \( -name '__pycache__' -o -name 'tests' -o -name 'test' \) -type d -prune -exec rm -rf {} + \
    && find /opt/venv \( -name '*.pyc' -o -name '*.pyi' \) -type f -delete

# Stage 2: runtime. Only the venv and the app code; no pip, no build leftovers.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TORCH_HOME=/opt/venv/torch_cache \
    PATH="/opt/venv/bin:$PATH"

# Upgrade base packages to patch OS vulnerabilities
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

COPY --from=build /opt/venv /opt/venv
# The base image's own pip isn't needed either
RUN python -m pip uninstall -y pip setuptools wheel 2>/dev/null || true

WORKDIR /app
COPY app ./app
COPY .c2pa ./.c2pa

# Unprivileged user. The C2PA signing key and .env are NOT baked into the image: the
# key is mounted read-only at /app/.c2pa, settings come from env.
RUN useradd --system --uid 10001 --no-create-home apiuser
USER apiuser

EXPOSE 8000

# --root-path /api: served under /api by nginx. Per-IP rate limits are nginx's job
# (frontend/nginx/default.conf), so the API doesn't need the client's IP.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
    "--root-path", "/api"]
