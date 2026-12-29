FROM ghcr.io/astral-sh/uv:0.11.32 AS uv

FROM python:3.13.18-trixie AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /source
COPY pyproject.toml uv.lock ./
COPY service/pyproject.toml service/README.md service/
RUN uv sync --locked --no-dev --package chiller-forecast --no-install-workspace
COPY service/src service/src
RUN uv sync --locked --no-dev --package chiller-forecast --no-editable \
 && cp /usr/lib/*-linux-gnu/libgomp.so.1 /app/

FROM scratch AS supercronic-amd64
ADD --chmod=755 --checksum=sha256:e618162b8c48b42027460defcfebf68349011c99c65e263a9965623a035be48f https://github.com/aptible/supercronic/releases/download/v0.2.52/supercronic-linux-amd64 /supercronic

FROM scratch AS supercronic-arm64
ADD --chmod=755 --checksum=sha256:24b5a952bd025cb4d49f900b9c68e3d7c525e155296b08457cb9bc6514be2a1d https://github.com/aptible/supercronic/releases/download/v0.2.52/supercronic-linux-arm64 /supercronic

FROM supercronic-$TARGETARCH AS supercronic

FROM python:3.13.18-slim-trixie
COPY --from=supercronic /supercronic /usr/local/bin/supercronic
COPY --from=build /app/libgomp.so.1 /usr/local/lib/
RUN ldconfig \
 && useradd --system --uid 10001 --create-home app \
 && install --directory --owner=app /mlartifacts
COPY --from=build /app/.venv /app/.venv
COPY service/crontab /app/crontab
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Kuala_Lumpur
ARG GIT_SHA=unknown
ENV GIT_SHA=$GIT_SHA
WORKDIR /app
USER app
ENTRYPOINT ["chiller"]
CMD ["--help"]
