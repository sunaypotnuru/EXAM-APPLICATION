# =============================================================================
# EXAMPROCTOR (v2) — PRODUCTION IMAGE
# =============================================================================
# Stage 1 builds the React frontend; stage 2 is the exam server with every
# language toolchain students may use:
#   Python 3.12 · C/C++ (GCC 12) · Java 17 · Node.js + TypeScript · Go · Rust
#   PHP · Ruby · R · Bash · SQL clients (MariaDB/MySQL, PostgreSQL, SQLite)
# Build:  docker compose build      Run:  docker compose up -d
# =============================================================================

# ---------- stage 1: frontend -------------------------------------------------
FROM node:22.18.0-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: server ---------------------------------------------------
FROM python:3.12.8-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

RUN find /etc/apt -type f -exec sed -i 's|http://|https://|g' {} + \
    && apt-get update && apt-get install -y --no-install-recommends \
        build-essential gcc g++ gdb make \
        openjdk-17-jdk-headless \
        nodejs npm \
        golang-go \
        rustc \
        php-cli \
        ruby \
        r-base-core \
        mariadb-client sqlite3 \
        iptables curl ca-certificates tini procps \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/keyrings/pgdg.asc \
    && chmod 644 /usr/share/keyrings/pgdg.asc \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && npm install -g typescript@5 @types/node@20 \
    && rm -rf /var/lib/apt/lists/* /root/.npm \
    && mkdir -p /opt/uai_pch/bits \
    && STDC_H="$(find /usr/include -name 'stdc++.h' -path '*/bits/stdc++.h' 2>/dev/null | head -n 1)" \
    && if [ -n "$STDC_H" ]; then g++ -std=gnu++20 -D_GNU_SOURCE -D_USE_MATH_DEFINES -O1 -x c++-header "$STDC_H" -o /opt/uai_pch/bits/stdc++.h.gch && chmod -R a+rX /opt/uai_pch; fi

WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN ln -sf /app/backend/requirements.txt /app/requirements.txt \
    && pip install --timeout 120 --retries 10 -r /app/backend/requirements.txt \
    && { find /usr/local/lib/python*/site-packages/nvidia/*/lib -maxdepth 0 -type d 2>/dev/null > /etc/ld.so.conf.d/00-nvidia-pip.conf || true; } \
    && ldconfig \
    && mkdir -p /opt/uai_mpl_cache \
    && (MPLBACKEND=Agg MPLCONFIGDIR=/opt/uai_mpl_cache python3 -c "import matplotlib.font_manager" 2>/dev/null || true) \
    && chmod -R a+rX /opt/uai_mpl_cache
# PyTorch (+cu132) installs CUDA 13 pip libraries while TensorFlow 2.22 requires CUDA 12
# runtime libraries; install the cu12 runtime libs alongside cu13 on x86_64 and refresh ldconfig.
RUN if [ "$(uname -m)" = "x86_64" ]; then \
        pip install --no-cache-dir --timeout 120 --retries 10 \
            "nvidia-cublas-cu12<13.0,>=12.5.3.2" \
            "nvidia-cuda-cupti-cu12<13.0,>=12.5.82" \
            "nvidia-cuda-nvcc-cu12<13.0,>=12.5.82" \
            "nvidia-cuda-nvrtc-cu12<13.0,>=12.5.82" \
            "nvidia-cuda-runtime-cu12<13.0,>=12.5.82" \
            "nvidia-cufft-cu12<12.0,>=11.2.3.61" \
            "nvidia-curand-cu12<11.0,>=10.3.6.82" \
            "nvidia-cusolver-cu12<12.0,>=11.6.3.83" \
            "nvidia-cusparse-cu12<13.0,>=12.5.1.3" \
            "nvidia-nvjitlink-cu12<13.0,>=12.5.82"; \
    fi \
    && { find /usr/local/lib/python*/site-packages/nvidia/*/lib -maxdepth 0 -type d 2>/dev/null > /etc/ld.so.conf.d/00-nvidia-pip.conf || true; } \
    && ldconfig

COPY backend/ /app/backend/
COPY agent/ /app/agent/
COPY client_agent/ /app/client_agent/
RUN mkdir -p /app/client_agent/dist /opt/client_agent_dist \
    && if [ -n "$(ls -A /app/client_agent/dist 2>/dev/null)" ]; then cp -a /app/client_agent/dist/. /opt/client_agent_dist/; fi
COPY tests/ /app/tests/
COPY supabase_schema.sql pre_exam_check.bat stop_server.bat SETUP_GPU_DOCKER.bat README.md pytest.ini /app/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY --from=web /web/dist /app/frontend/dist
COPY frontend/package.json /app/frontend/package.json
COPY frontend/src/ /app/frontend/src/
COPY scripts/ /app/scripts/
RUN ln -s /app/frontend /app/frontend-react

# -----------------------------------------------------------------------------
# SECURITY ARCHITECTURE & PRIVILEGE MODEL (MEDIUM-003 AUDIT REMEDIATION):
# Container process starts with root (UID 0) within the container namespace.
# Root is strictly required for two fundamental security mechanisms:
#   1. Dynamic POSIX privilege dropping: The backend executes untrusted student
#      programs under dynamically allocated, unprivileged UIDs (e.g. 200000-250000)
#      via POSIX setuid/setgid/setgroups (CAN_DROP_PRIVS=True in polyglot_sandbox.py).
#      Only root / CAP_SETUID can switch to arbitrary dynamic unprivileged UIDs on demand.
#   2. Kernel network isolation: The container entrypoint configures iptables
#      rules (-m owner --uid-owner) requiring CAP_NET_ADMIN to block untrusted code
#      from accessing the local network, host, or internet.
#
# HARDENING MEASURES APPLIED:
#   - Entire application directory is hardened and made non-writable: chmod -R go-w /app
#   - Workspaces and data directories have restricted traversal permissions (chmod 711)
#   - Sensitive credentials and keys have strict file modes (chmod 600)
#   - Student code executes under isolated UIDs with strict RLIMIT_* constraints
# -----------------------------------------------------------------------------
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh \
    && chmod 755 /usr/local/bin/docker-entrypoint.sh \
    && rm -f /app/backend/.env \
    && mkdir -p /app/data && chmod 711 /app/data \
    && chmod -R go-w /app \
    && chmod 711 /app/backend \
    && chmod 600 /app/backend/*.py \
    && chmod 755 /app/backend/sandbox_hooks \
    && chmod 644 /app/backend/sandbox_hooks/*.py \
    && (chmod 700 /app/agent /app/client_agent /opt/client_agent_dist /app/tests /app/scripts 2>/dev/null || true)

ENV HOST=0.0.0.0 \
    PORT=8000 \
    EXAM_DATA_DIR=/app/data \
    SQLITE_PATH=/app/data/local_exam_store_v7.sqlite3 \
    NVIDIA_VISIBLE_DEVICES=all \
    NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    CUDA_MODULE_LOADING=LAZY \
    PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True \
    TF_FORCE_GPU_ALLOW_GROWTH=true
EXPOSE 8000
WORKDIR /app/backend

HEALTHCHECK --interval=15s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -fs http://localhost:8000/api/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-max-size", "4194304", "--timeout-keep-alive", "15", "--limit-concurrency", "8000", "--backlog", "4096"]
