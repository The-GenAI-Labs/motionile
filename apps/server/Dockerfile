ARG PROMPTGUARD_SOURCE=empty

FROM ghcr.io/astral-sh/uv:0.13.0 AS uv

FROM python:3.13.16-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"
RUN apt-get update \
    && apt-get upgrade --yes \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --yes --root-user-action ignore pip \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app
WORKDIR /app

FROM base AS api-build
COPY --from=uv /uv /usr/local/bin/uv
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-default-groups --no-install-project
COPY pyproject.toml uv.lock alembic.ini ./
COPY src ./src
COPY migrations ./migrations
COPY seeds ./seeds
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --no-editable

FROM base AS worker-build
COPY --from=uv /uv /usr/local/bin/uv
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-default-groups --group render --no-install-project
COPY pyproject.toml uv.lock alembic.ini ./
COPY src ./src
COPY migrations ./migrations
COPY seeds ./seeds
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group render --no-editable

FROM base AS promptguard-onnx
COPY --from=uv /uv /usr/local/bin/uv
ENV HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HUB_DISABLE_UPDATE_CHECK=1
RUN --mount=type=secret,id=HF_TOKEN,env=HF_TOKEN \
    --mount=type=cache,target=/root/.cache/uv \
    set -eu; \
    if [ -z "${HF_TOKEN:-}" ]; then echo "PROMPTGUARD_SOURCE=export needs the HF_TOKEN build secret" >&2; exit 1; fi; \
    uv venv /tmp/hub; \
    uv pip install --python /tmp/hub/bin/python "huggingface-hub==2.4.0"; \
    /tmp/hub/bin/hf download meta-llama/Llama-Prompt-Guard-2-86M \
      --revision a8ded8e697ce7c355e395a0df51f94adb4a2fd27 --local-dir /tmp/source/pg2-86m \
      --include "*.json" "model.safetensors" "LICENSE" "USE_POLICY.md"; \
    /tmp/hub/bin/hf download meta-llama/Llama-Prompt-Guard-2-22M \
      --revision 11614a155199674a0a95e6602d6ab0417b790ed0 --local-dir /tmp/source/pg2-22m \
      --include "*.json" "model.safetensors" "LICENSE" "USE_POLICY.md"; \
    uv venv /tmp/export; \
    uv pip install --python /tmp/export/bin/python --index-url https://download.pytorch.org/whl/cpu "torch==2.15.0+cpu"; \
    uv pip install --python /tmp/export/bin/python "transformers==4.57.6" "optimum==2.1.0" "optimum-onnx[onnxruntime]==0.1.0"; \
    for model in pg2-86m pg2-22m; do \
      HF_HUB_OFFLINE=1 /tmp/export/bin/optimum-cli export onnx --model "/tmp/source/${model}" --task text-classification "/models/${model}/onnx"; \
      /tmp/export/bin/optimum-cli onnxruntime quantize --onnx_model "/models/${model}/onnx" --avx512_vnni -o "/models/${model}/int8"; \
      cp "/tmp/source/${model}/tokenizer.json" "/models/${model}/tokenizer.json"; \
    done; \
    cp /tmp/source/pg2-86m/LICENSE /tmp/source/pg2-86m/USE_POLICY.md /models/; \
    rm -rf /tmp/hub /tmp/export /tmp/source

FROM api-build AS promptguard-export
COPY scripts/promptguard_parity.py /opt/parity/promptguard_parity.py
COPY evals/datasets /opt/parity/datasets
RUN --mount=type=bind,from=promptguard-onnx,source=/models,target=/models \
    set -eu; \
    python /opt/parity/promptguard_parity.py --source /models --datasets /opt/parity/datasets --output /opt/models/prompt-guard-2; \
    cp /models/LICENSE /models/USE_POLICY.md /opt/models/prompt-guard-2/; \
    echo 'Llama 4 is licensed under the Llama 4 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved.' > /opt/models/prompt-guard-2/NOTICE

FROM base AS promptguard-empty
RUN mkdir -p /opt/models/prompt-guard-2

FROM promptguard-${PROMPTGUARD_SOURCE} AS promptguard

FROM base AS rds-ca
ARG RDS_CA_BUNDLE_URL=https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem
ARG RDS_CA_BUNDLE_SHA256=90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b
RUN python -c "import hashlib, os, sys, urllib.request; data = urllib.request.urlopen(os.environ['RDS_CA_BUNDLE_URL'], timeout=60).read(); digest = hashlib.sha256(data).hexdigest(); expected = os.environ['RDS_CA_BUNDLE_SHA256']; digest == expected or sys.exit(f'RDS CA bundle sha256 {digest} does not match the pinned {expected}'); os.makedirs('/etc/motionile/certs', exist_ok=True); open('/etc/motionile/certs/rds-global-bundle.pem', 'wb').write(data)" \
    && chmod 0755 /etc/motionile /etc/motionile/certs \
    && chmod 0444 /etc/motionile/certs/rds-global-bundle.pem

FROM base AS api
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=api-build --chown=app:app /app /app
COPY --from=promptguard /opt/models/prompt-guard-2 /opt/models/prompt-guard-2
COPY --from=rds-ca /etc/motionile/certs/rds-global-bundle.pem /etc/motionile/certs/rds-global-bundle.pem
COPY --chown=app:app tests/fixtures/compositions /app/golden
COPY --chown=app:app tests/fixtures/llm /app/fixtures/llm
COPY --chown=app:app evals /app/evals
ENV PYTHONPATH=/app
USER app
EXPOSE 8000
CMD ["uvicorn", "motionile.entrypoints.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header", "--no-access-log"]

FROM base AS worker
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ffmpeg fonts-noto-core fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*
COPY --from=worker-build --chown=app:app /app /app
COPY --from=rds-ca /etc/motionile/certs/rds-global-bundle.pem /etc/motionile/certs/rds-global-bundle.pem
COPY --chown=app:app tests/fixtures/compositions /app/golden
COPY --chown=app:app evals /app/evals
ENV PYTHONPATH=/app
RUN playwright install --with-deps chromium \
    && chown -R app:app /ms-playwright \
    && rm -rf /var/lib/apt/lists/*
USER app
CMD ["procrastinate", "--app=motionile.entrypoints.worker.app", "worker", "--queues=render", "--concurrency=1"]
