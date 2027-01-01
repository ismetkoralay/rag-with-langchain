# Stage 1: Install Python 3.14 and dependencies via uv
FROM ghcr.io/astral-sh/uv:0.13.7-debian-slim AS build

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/python

WORKDIR /app
RUN uv python install 3.14
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-editable

COPY README.md ./
COPY src/ ./src/
RUN uv sync --locked --no-dev --no-editable

# Stage 2: Minimal Google Distroless runtime (nonroot)
FROM gcr.io/distroless/cc-debian13:nonroot

WORKDIR /app
COPY --from=build /opt/python /opt/python
COPY --from=build /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1

ENTRYPOINT []
CMD ["/app/.venv/bin/fastapi", "run", "--entrypoint", "sre_assistant.api.app:app", "--port", "8000"]
