[![CI](https://github.com/rickyphewitt/smplFrm/actions/workflows/ci.yml/badge.svg)](https://github.com/rickyphewitt/smplFrm/actions/workflows/ci.yml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Release](https://img.shields.io/github/v/release/rickyphewitt/smplFrm)](https://github.com/rickyphewitt/smplFrm/releases/latest)
[![Docker Pulls](https://img.shields.io/docker/pulls/smplfrm/smplfrm)](https://hub.docker.com/r/smplfrm/smplfrm)
[![License](https://img.shields.io/github/license/rickyphewitt/smplFrm)](LICENSE)
___

<p align="center">
  <img src="assets/smplfrm-logo-1200x400.png" alt="smplFrm Logo" width="600">
</p>

<p align="center">
  <em>Digital photoframe for displaying photos on any device that has a web browser</em>
</p>

![UI](examples/exampleWithAllPlugins.png)


## Run
### Native
* Install [uv](https://docs.astral.sh/uv/getting-started/installation/) (see [Python](#python) below)
* After downloading this repo create the Python virtual environment (`.venv`)
  * `make packages`
* Run the required docker services
  * `make docker-services`
* Run the server
  * `make run`
* Browse to `http://localhost:8321`
* Put your photos in the `library` folder (or set `SMPL_FRM_LIBRARY_DIRS`) and re-run the server

### Docker
The recommended way to run smplFrm is with Docker Compose. One image runs three services: the web server, the Celery worker and Celery beat. Redis is the fourth service.

### Docker Compose
Create a `compose.yaml` with the following. Fill in the four values marked `Set me`: your photo folder, `SMPL_FRM_HOST` and the two secrets. Generate each secret with `openssl rand -hex 32` (or `python3 -c "import secrets; print(secrets.token_hex(32))"`). Docker Engine 25 or newer is needed for the image health check.
```yaml
# Fill in the four values marked "Set me" below, then run: docker compose up -d
#
# Settings shared by the three smplFrm services: web, worker and beat.
x-smpl-frm: &smpl-frm
    image: smplfrm/smplfrm:v1.0.0
    restart: unless-stopped
    environment:
        SMPL_FRM_LIBRARY_DIRS: /app/library
        # Set me: the name or IP of the machine running Docker. Every screen
        # must open this same name, for example http://192.168.1.20:8321.
        SMPL_FRM_HOST: 192.168.1.20
        # Set me: generate with `openssl rand -hex 32`.
        DJANGO_SECRET_KEY: generate-me
        REDIS_HOST: cache
        # Set me: generate with `openssl rand -hex 32`. The cache service
        # below reads the same value.
        REDIS_PASSWORD: &redis-password generate-me
        PYTHONUNBUFFERED: "1"
    volumes:
        # Set me: the folder with your photos.
        - /path/to/your/photos:/app/library
        # Keeps your settings across upgrades.
        - smplfrm-db:/app/src/smplfrm/db

services:
    smpl_frm:
        <<: *smpl-frm
        command: web
        stop_grace_period: 40s
        ports:
          - "8321:8321"
        depends_on:
          - cache

    worker:
        <<: *smpl-frm
        command: worker
        stop_grace_period: 40s
        healthcheck:
            disable: true
        depends_on:
          - smpl_frm
          - cache

    beat:
        <<: *smpl-frm
        command: beat
        healthcheck:
            disable: true
        depends_on:
          - smpl_frm
          - cache

    cache:
        image: redis:8.12.0-alpine
        restart: unless-stopped
        command: sh -c "redis-server --requirepass $$REDIS_PASSWORD"
        environment:
            REDIS_PASSWORD: *redis-password

volumes:
    smplfrm-db:
```
Run `docker compose up -d` and browse to `http://<SMPL_FRM_HOST>:8321`. Check `docker compose ps` again after a few minutes: `smpl_frm` should be `healthy` and `smpl_frm`, `worker` and `beat` all `running`. The first `healthy` can come before the worker and beat are up.

The `smplfrm-db` volume keeps your settings across upgrades. `docker compose down` keeps it; `docker compose down -v` deletes it. To upgrade, change the image tag and see [Upgrade](https://github.com/rickyphewitt/smplFrm/wiki/Docker#upgrade) and [Backup and restore](https://github.com/rickyphewitt/smplFrm/wiki/Docker#backup-and-restore). For detailed configuration see the [Docker wiki page](https://github.com/rickyphewitt/smplFrm/wiki/Docker).

### Default Passwords

These environment variables have insecure defaults. The quick start above sets both; **change them** in any non-development deployment:

| Variable | Default when unset | How to generate a secure value |
|----------|---------|-------------------------------|
| `DJANGO_SECRET_KEY` | `django-insecure-1s5!+gf*u0x34#3+@1w%=np!^1o_ee$@$!_j2c!uh!aidkr3ja` (public, from `settings.py`) | `openssl rand -hex 32` |
| `REDIS_PASSWORD` | `change-me` (from `settings.py`) | `openssl rand -hex 32` |

Use hex values. In `compose.yaml` a `$` starts a Compose variable and ` #` starts a comment, and the Redis password is also put into a `redis://` URL, where `/` or `@` breaks it.

### Docker Hub Labels
Repo: https://hub.docker.com/r/smplfrm/smplfrm

* `vX.Y.Z` – releases, for example `v1.0.0`. Recommended.
* `vX.Y` – minor alias, for example `v1.0`. Points to the newest patch release.
* `latest` – newest release.
* `main` – newest commit on `main`, for testing.
* Releases before v0.5.0 use tags without the `v` (`0.4.0`).

### Verifying Image Provenance
Every image pushed to Docker Hub carries a [build provenance attestation](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations) signed by the publish workflow. It binds the image digest to the commit, workflow, and run that built it, so you can confirm an image came from this repository rather than from someone holding registry credentials.

Verify a tag with the [GitHub CLI](https://cli.github.com/):
```bash
gh attestation verify oci://smplfrm/smplfrm:v1.0.0 \
  --owner rickyphewitt \
  --signer-workflow rickyphewitt/smplFrm/.github/workflows/docker.yml
```
Add `--bundle-from-oci` to read the attestation from Docker Hub instead of the GitHub API.

* Verification applies to the digest a tag currently resolves to, not to the tag itself. If a tag is moved, re-run the command to check whether the new image is attested.
* `--signer-workflow` is what makes the result meaningful. Without it you only prove that something in the organization signed the image.
* An attestation records where an image came from, not that it was intended for release. `main` images are attested too. Pull request images are not.

### Environment variables
For a full list of environment variables see the [Environment Variable wiki page](https://github.com/rickyphewitt/smplFrm/wiki/Environment-Variables)

### API
For the API standard and resource documentation see [docs/API.md](docs/API.md).

## Development

### JavaScript
This project uses [Vitest](https://vitest.dev/) for testing, [ESLint](https://eslint.org/) for linting, and [Prettier](https://prettier.io/) for formatting JavaScript files.

**Setup:**
```bash
make packages-js
```

**Run tests:**
```bash
make test-js              # Run tests once (silent mode)
make test-js-watch        # Watch mode for development
make test-js-coverage     # Generate coverage report
```

**Lint & format:**
```bash
npm run lint              # Check for lint errors
npm run lint:fix          # Auto-fix lint errors
npm run format            # Format all JS files with Prettier
npm run format:check      # Check formatting without writing
```
The pre-commit hook (`make pre-commit`) runs ESLint (`--fix`) and Prettier on staged JS files using the versions in `node_modules`, so run `make packages-js` first. The `Lint JavaScript` CI workflow runs `npm run lint` and `npm run format:check`.

**Test location:** Tests are in `tests/javascript/` to avoid Django static bundling.

### Python
This repo uses Python 3.14 and [uv](https://docs.astral.sh/uv/) to manage the interpreter, virtual environment, and dependencies. `pyproject.toml` declares dependencies and `uv.lock` pins exact versions.

**Install uv** (0.12.18 or newer) using one of the [official methods](https://docs.astral.sh/uv/getting-started/installation/):
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # standalone installer
pipx install uv                                   # or pipx
brew install uv                                   # or Homebrew
```
uv downloads Python 3.14 automatically if it is not already installed (version set in `.python-version`).

**Setup and run:**
```bash
make packages             # Create .venv from uv.lock (includes dev tools)
make run                  # Collect static files, migrate, and run the dev server on :8321
make test                 # Run the Python test suite
```

**Dependencies:**
* Add or change dependencies in `pyproject.toml` (dev-only tools go in `[dependency-groups] dev`), then run `make lock` and commit both `pyproject.toml` and `uv.lock`
* `make packages` and the other Python targets fail if `uv.lock` is out of date with `pyproject.toml`
* `make packages-clean` removes `.venv` (and the virtualenv left by the previous pip-based setup)
* Set `UV=/path/to/uv` to use a uv binary that is not on `PATH` (e.g. `make UV=/opt/uv/bin/uv packages`)

**Migrating from the previous pip-based setup:** install uv, then run `make packages-clean packages pre-commit`.

### Code Formatting
* This repo uses [Ruff](https://docs.astral.sh/ruff/) to format (88-column lines) and lint Python code; its version is pinned in `uv.lock` and its settings live in `pyproject.toml`
* Run `make pre-commit` to install the pre-commit hook, which runs `ruff check --fix` and `ruff format` on staged Python files
* `make lint` checks lint and formatting without changing files (the same checks as the `Lint Python` CI workflow)
* `make format` applies lint fixes and formats all Python files
* To mostly ignore the commits that formatted the repo run `make ignore-format-commit`

## AI
PR's that include AI generated code is permitted. They undergo the same scrutiny as PR's that are unassisted by AI.
However, there are some additional guidelines that should be used for AI commits:
* The code while written by AI needs to be understood by the author. 
  * The Author must be able to articulate what the code does and the feature/bug/ect it is trying to solve.
* Comments on a PR should *NOT* be generated by AI but by a human. 

### AI Guidelines

This project uses a three-layer pattern for AI coding guidelines:

| Layer | Location | Purpose |
|-------|----------|---------|
| Knowledge | `ai/` | Tool-agnostic markdown — single source of truth |
| Adapters | `.kiro/steering/`, `.claude/rules/` | Thin pointers that load knowledge files |
| Personal | `.kiro/steering/local/`, `CLAUDE.local.md` | Gitignored personal overrides |

**Supported tools:** Kiro, Claude Code

| Tool | Adapter Location |
|------|-----------------|
| Kiro | `.kiro/steering/<topic>.md` |
| Claude Code | `.claude/rules/<topic>.md` + `CLAUDE.md` |

**Adding a new topic:** Create `ai/<topic>.md`, then add adapter files for each tool.

**Onboarding a new AI tool:** See [`ai/README.md`](ai/README.md) for step-by-step instructions.

## Contributing and security
See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately via [SECURITY.md](SECURITY.md).

## License
Apache-2.0. See [LICENSE](LICENSE).
