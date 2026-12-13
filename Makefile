
# Python targets run through uv (https://docs.astral.sh/uv/).
# UV: uv executable; override with `make UV=/path/to/uv <target>`.
# UV_SYNC_FLAGS: flags for `uv sync` in `packages`. `--locked` fails if uv.lock
#   is out of date with pyproject.toml instead of rewriting it.
# UV_RUN_FLAGS: flags for `uv run`. `--locked` keeps the environment in sync and
#   fails on a stale lock. The container sets `--no-sync` so runtime targets never
#   resolve, download, or modify the environment built into the image.
UV ?= uv
UV_SYNC_FLAGS ?= --locked
UV_RUN_FLAGS ?= --locked
UV_RUN = $(UV) run $(UV_RUN_FLAGS)
NPM = npm

check-uv:
	@command -v $(UV) >/dev/null 2>&1 || { \
		echo "error: uv not found (UV=$(UV))." >&2; \
		echo "Install uv: https://docs.astral.sh/uv/getting-started/installation/" >&2; \
		echo "Or point to it with: make UV=/path/to/uv <target>" >&2; \
		exit 1; }

packages: check-uv
	$(UV) sync $(UV_SYNC_FLAGS)

packages-clean:
	rm -fr ./.venv ./local_venv

packages-js:
	$(NPM) install

packages-js-clean:
	rm -fr ./node_modules ./package-lock.json

# Regenerates the vendored Iconoir glyph subset in smplfrm/static/icons/ and
# the theme font faces in smplfrm/static/fonts/ from the pinned npm packages.
# Those files are committed because the runtime image ships no node_modules.
# Re-run after bumping a pin in package.json, referencing a new iconoir-*
# class, or adding a face to FONT_FACES in the script, then `make test` to
# check the static contract tests. Requires `make packages-js` first; invoked
# via bash so no exec bit is needed.
vendor-assets:
	bash ./scripts/vendor_assets.sh

lock: check-uv
	$(UV) lock

# Ruff (version from uv.lock). `lint` only reports; `format` rewrites files.
# `format` always runs the formatter, then exits non-zero if lint findings that
# need a manual fix remain.
lint: check-uv
	$(UV_RUN) ruff check .
	$(UV_RUN) ruff format --check .

format: check-uv
	$(UV_RUN) ruff check --fix .; status=$$?; \
	$(UV_RUN) ruff format . && exit $$status

run: staticfiles migrations
	cd ./src/smplfrm; $(UV_RUN) python manage.py runserver 0.0.0.0:8321

# Settings (bind, workers, timeouts) come from src/smplfrm/gunicorn.conf.py,
# shared with docker/images/entrypoint.sh.
run-gunicorn: staticfiles migrations
	cd ./src/smplfrm; $(UV_RUN) gunicorn smplfrm.wsgi:application

staticfiles: check-uv
	cd ./src/smplfrm; $(UV_RUN) python manage.py collectstatic --noinput

migrations: check-uv
	cd ./src/smplfrm; $(UV_RUN) python manage.py migrate

makemigrations: check-uv
	cd ./src/smplfrm; $(UV_RUN) python manage.py makemigrations

# `--junitxml` is absolute: $(CURDIR) is make's invocation directory (the repo
# root), so the report lands in tests/test-reports/ no matter what the recipe
# `cd`s into. .github/workflows/ci.yml uploads that directory; it is gitignored.
test: check-uv
	cd ./src/smplfrm; $(UV_RUN) pytest --junitxml="$(CURDIR)/tests/test-reports/junit.xml"

test-js:
	$(NPM) test

test-js-watch:
	$(NPM) run test:watch

test-js-coverage:
	$(NPM) run test:coverage

start-celery: check-uv
	cd ./src/smplfrm; $(UV_RUN) python -m celery -A smplfrm worker -E -l info
start-celery-beat: check-uv
	cd ./src/smplfrm; $(UV_RUN) python -m celery -A smplfrm beat -l info

docker-services:
	cd ./docker/compose; docker compose -f services.yaml up -d

# The image has no .git, so the version shown on the About page is passed
# in as a build arg (see docker/images/Dockerfile).
DOCKER_VERSION = SMPL_FRM_VERSION=$$(../../scripts/generate_version.sh /dev/stdout)

docker-run:
	cd ./docker/compose; $(DOCKER_VERSION) docker compose -f compose.yaml up

docker-run-no-cache:
	cd ./docker/compose; $(DOCKER_VERSION) docker compose -f compose.yaml up --build

pre-commit: packages
	$(UV_RUN) pre-commit install

ignore-format-commit:
	git config blame.ignoreRevsFile .git-blame-ignore-revs

version:
	./scripts/generate_version.sh
