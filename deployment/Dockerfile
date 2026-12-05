# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
#
# ADK API server + adjuster dashboard for Cloud Run.
# Build from the repository root:
#   docker build -f deployment/Dockerfile -t claims-desk .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY claimsdesk ./claimsdesk
RUN uv sync --frozen --no-dev --extra live

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 app
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PORT=8080 \
    GOOGLE_GENAI_USE_VERTEXAI=TRUE CLAIMSDESK_STORE=firestore
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY claimsdesk ./claimsdesk
COPY data ./data
COPY deployment/server.py ./deployment/
USER app
EXPOSE 8080
# Cloud Run routes traffic to the container port, so bind all interfaces inside it.
CMD ["sh", "-c", "uvicorn deployment.server:app --host 0.0.0.0 --port ${PORT} --proxy-headers"]
