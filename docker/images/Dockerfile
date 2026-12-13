# Both stages share this base, so the virtual environment built in `builder`
# links to the same /usr/local/bin/python3.14 in the runtime image.
FROM python:3.14-slim AS base

# Builder: uv resolves uv.lock into /app/.venv. Nothing from this stage but
# the environment reaches the runtime image.
FROM base AS builder

# Install uv from the official image, pinned by version and digest.
# Keep the version in sync with .github/workflows/ci.yml and lint-python.yml
# (setup-uv `version`); it must be >= pyproject.toml ([tool.uv] required-version).
COPY --from=ghcr.io/astral-sh/uv:0.12.20@sha256:100047e74f30778ab704942321a09750d6158739573ff58bf3924085cc6cd2d8 /uv /uvx /bin/

WORKDIR /app

# uv build settings (https://docs.astral.sh/uv/reference/environment/):
# - use the base image's Python 3.14; never download a managed interpreter
# - precompile bytecode so the environment works without runtime writes
# - copy (not hardlink) packages out of the build cache mount
ENV UV_PYTHON_PREFERENCE=only-system \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Runtime dependencies only, the same as `make packages
# UV_SYNC_FLAGS="--locked --no-dev"`: the dev dependency group (pytest,
# pre-commit, ...) is excluded from the image.
COPY pyproject.toml uv.lock .python-version /app/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# Runtime: the environment from `builder` plus the app source. No uv.
FROM base

# gosu drops to the smplfrm user in entrypoint.sh. opencv-python-headless
# bundles the libraries it needs, so no GL or GLib packages are installed.
RUN apt-get update && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd -g 1000 smplfrm && \
    useradd -u 1000 -g 1000 -m -s /bin/bash smplfrm

WORKDIR /app

# Commands run from the environment directly; `python` is /app/.venv/bin/python.
ENV VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

# --chown sets ownership in the same layer. A separate `chown -R` would copy
# every file into a new layer and double the size of /app.
COPY --from=builder --chown=smplfrm:smplfrm /app/.venv /app/.venv
COPY --chown=smplfrm:smplfrm . /app
COPY --chown=smplfrm:smplfrm docker/images/entrypoint.sh /app/entrypoint.sh

# Version shown on the About page. The image has no .git or git, so
# generate_version.sh writes this build arg: .github/workflows/docker.yml
# passes the release tag, or the short commit hash for main and PRs. A build
# without it shows "unknown". Declared here so a new value rebuilds only this
# layer.
ARG SMPL_FRM_VERSION=

# Create writable directories and write VERSION
# - db: SQLite database and migrations
# - staticfiles: collectstatic output
# - /app: .cache for spotipy tokens
RUN mkdir -p /app/src/smplfrm/db /app/src/smplfrm/staticfiles && \
    chown smplfrm:smplfrm /app /app/src/smplfrm/db /app/src/smplfrm/staticfiles && \
    ./scripts/generate_version.sh /app/VERSION

EXPOSE 8321

ENTRYPOINT ["/app/entrypoint.sh"]
