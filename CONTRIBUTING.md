# Contributing to smplFrm

Thanks for helping. smplFrm is a small project with one maintainer, so short, focused pull requests get reviewed fastest.

## Where to start

- **New here?** Pick an issue labeled [`good first issue`](https://github.com/rickyphewitt/smplFrm/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/rickyphewitt/smplFrm/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22).
- **Found a bug?** [Open an issue](https://github.com/rickyphewitt/smplFrm/issues/new) with the smplFrm version (Settings → About), your browser and device, and the steps to reproduce it.
- **Have a bigger idea?** Open an issue first so we can agree on the approach before you write code.
- **Found a security problem?** Do not open a public issue. Use [private vulnerability reporting](https://github.com/rickyphewitt/smplFrm/security/advisories/new).

## Development setup

You need:

| Tool | Version | Where it is set |
|------|---------|-----------------|
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | 0.12.18 or newer | `pyproject.toml` (`[tool.uv] required-version`) |
| Python | 3.14 (uv downloads it for you) | `.python-version` |
| Node.js | 24 | `.nvmrc` |
| Docker with Compose | any recent | runs Redis for local development |

Then, from the repo root:

```bash
make packages         # create .venv from uv.lock (includes dev tools)
make packages-js      # install JavaScript dev tools into node_modules
make docker-services  # start Redis (docker/compose/services.yaml)
make pre-commit       # install the pre-commit hook (Ruff, ESLint, Prettier)
make run              # collect static files, migrate, and serve on :8321
```

Browse to `http://localhost:8321`. The sample photos in `library/` are shown by default.

Background jobs (library scans, image cache) run in Celery. Start them in two more terminals when you work on tasks:

```bash
make start-celery
make start-celery-beat
```

To run the full app as a container instead, use `make docker-run` (builds from `docker/compose/compose.yaml`).

## Tests, lint and format

Run these before you open a pull request. CI runs the same checks.

```bash
make test             # Python tests (pytest)
make test-js          # JavaScript tests (Vitest)
make lint             # Ruff lint + format check, no changes
npm run lint          # ESLint
npm run format:check  # Prettier check
```

- Run `make packages-js` before `make test`. Some Python tests compare vendored static assets against the npm packages and skip themselves when `node_modules` is missing.
- `make format`, `npm run lint:fix` and `npm run format` fix what they can. The pre-commit hook also runs them on staged files.
- JavaScript tests live in `tests/javascript/`.

### Upgrade tests

CI checks that the image built from a pull request upgrades cleanly from each supported release (`v0.5.0`, `v0.6.0`, `v0.7.0`). The `upgrade_test` job in `.github/workflows/docker.yml` runs `scripts/upgrade_test.py` once per release. It runs three more times: from the newest release with web, worker and beat in their own containers, from `v0.6.0` with the built-in Default preset active, and once from a build of the last commit before first-run setup existed (the `frames` leg, below).

The script starts the old release with its own Redis on a new volume, saves a custom config, a weather plugin setting and (from `v0.7.0`) an active library filter, then starts your image on the same volume. It fails if the logs show `OperationalError`, `Traceback` or `no such table`, if a saved setting changed, if the photo list changed, or if `/health` or `/ready` does not answer 200. Each smplFrm container maps `api.open-meteo.com` to its own loopback address, so no real weather request is made: the weather refresh fails with a connection error that the log scan allows, and the test therefore does not exercise a real weather fetch. A leg takes about 1 minute on a laptop.

The `frames` leg answers a different question: does an upgrade leave every screen that was showing photos still showing them? No release tag has the frame tables, so the leg builds the commit named in `FRAME_START_COMMIT` (in `docker.yml`) instead of pulling a release. It loads the frame page twice with no cookie, which registers two frames, each with its own cookie, and checks that both read the photo list. After the upgrade it checks that both still read the same list (not a 401) and that both frames are active. A `blocked` or removed frame cannot be made in that old build, so the migration test (`test_active_frames_migration.py`) covers those. The `FRAME_START_COMMIT` value does not move.

The `frames` leg is temporary. Once any release has the frame tables, end it like the old image name: delete `FRAME_START_COMMIT` in `docker.yml`, the two steps that check out and build the start commit, and the longer `timeout-minutes`; add that release to `START_IMAGES` and point the `frames` entry of the matrix at it with `from:`, like the other legs; delete the `frames` line of the "Run the upgrade test" step; make `scripts/upgrade_test.py` seed the two frames for a release start too (only `--from-image` does today), then drop `--from-image` and the build-the-start-commit lines in "Run it yourself" below; and delete these two paragraphs.

The upgrade test runs in the same workflow as the PR image build. If any leg fails, the PR image is not pushed to Docker Hub (`smplfrm/smplfrm-pr:pr-<number>`). Fix the leg, or re-run it if Docker Hub had a bad minute, to get the image.

It also runs on every push to `main` and on every published release, against the image just pushed to Docker Hub (pulled by digest). Those images are already public when the test runs, so a red leg there does not stop them: it marks the run red so the release can be fixed or pulled.

A red leg on a release run means users who pull `latest` may already have an image that does not upgrade cleanly. First re-run the failed legs once: a Docker Hub or runner problem can also turn a leg red. Roll back only if the same leg fails again. Then someone with Docker Hub access points `latest` and `vX.Y` back to the previous release's digest, and ships a fix as the next patch release.

Skip `vX.Y` if the bad release was `X.Y.0`; skip `latest` if it was a prerelease. Get `<previous-digest>` with `docker buildx imagetools inspect smplfrm/smplfrm:v<previous>`; its `Digest:` line prints `sha256:...`, which replaces the whole `sha256:<previous-digest>`.

```bash
docker buildx imagetools create -t smplfrm/smplfrm:latest -t smplfrm/smplfrm:vX.Y smplfrm/smplfrm@sha256:<previous-digest>
```

Until the old name is retired (see `OLD_IMAGE` in `.github/workflows/docker.yml`), `dke39vsh3gghs/smplfrm` has its own copy of those tags, so it needs the same fix, logged in to that account:

```bash
docker buildx imagetools create -t dke39vsh3gghs/smplfrm:latest -t dke39vsh3gghs/smplfrm:vX.Y smplfrm/smplfrm@sha256:<previous-digest>
```

Users who already pulled the bad image may need a restore from backup: its migrations may already have changed their database, and older code may not run on it. Check what the bad release's migration changed first.

Run it yourself with Docker and Python 3.10+:

```bash
docker build -f docker/images/Dockerfile -t smplfrm-local:latest .
python3 scripts/upgrade_test.py --from v0.6.0 --to smplfrm-local:latest
python3 scripts/upgrade_test.py --from v0.7.0 --to smplfrm-local:latest --split
python3 scripts/upgrade_test.py --from v0.6.0 --to smplfrm-local:latest --active-preset
# The frame run: build the start commit (see FRAME_START_COMMIT in docker.yml) first.
git worktree add --detach ../smplfrm-start 35c536e1d2f85fd045521b6fb581fc3d0ae36c46
docker build -f ../smplfrm-start/docker/images/Dockerfile -t smplfrm-start:local ../smplfrm-start
python3 scripts/upgrade_test.py --from-image smplfrm-start:local --to smplfrm-local:latest
```

It removes the containers, network and volume it made (named `smplfrm-upgrade-*`), but not the images it pulled. Add `--keep` to leave them for debugging.

To add a release, for example after `v1.0.0` ships:

1. Get its digest: `docker buildx imagetools inspect smplfrm/smplfrm:v1.0.0`.
2. Add a line for it to `START_IMAGES` in `scripts/upgrade_test.py`, with the tag in a comment.
3. Add it to `from` in the `upgrade_test` matrix, and move the `split` entry to it.

## How we work

- **Tests first.** Write a failing test, then the fix or feature. A regression gets a test that fails before the fix.
- **Branch per change.** Name it after the issue, for example `feature/133-plugin-architecture` or `fix/174-image-dimension-bounds`.
- **Conventional Commits.** `type(scope): description`, imperative mood, title under 72 characters. Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`.
- **Docs with the change.** If you change something a user sees, update the matching page in `docs/` (it syncs to the [wiki](https://github.com/rickyphewitt/smplFrm/wiki)). New environment variables go in `docs/Environment-Variables.md`.
- **Config fields.** If you add or remove a field on the `Config` model, update every preset JSON in `src/smplfrm/smplfrm/presets/`.
- **API changes** follow [`ai/api-standards.md`](ai/api-standards.md): JSON:API, `PUT` for updates (no `PATCH`), views call the service layer, and list endpoints are paginated.
- **No new dependencies without asking.** Open an issue or mention it in the PR first. If you add one, run `make lock` and commit both `pyproject.toml` and `uv.lock`.

The full guidelines live in [`ai/`](ai/), which is also what the project's AI tools read.

## Pull requests

- **One change per PR, squashed to one commit.**
- **Title** under 70 characters. Put details in the description.
- **Description** has three parts: what changed, how you tested it, and anything blocked or left out.
- **Link the issue** it closes (`Closes #123`).
- All CI checks must pass.

### AI-assisted pull requests

AI-generated code is welcome. It gets the same review as any other code. In addition:

- **You must understand the code.** Be ready to explain what it does and which bug or feature it addresses.
- **Write your own PR comments and replies.** Comments on a PR must come from a human, not an AI.
- **Add the `ai assisted` label** to the PR.

See the [AI section of the README](README.md#ai) for the policy and how the `ai/`, `.kiro/` and `.claude/` guidance files fit together.

## License

smplFrm is licensed under [Apache-2.0](LICENSE). By submitting a pull request you agree that your contribution is licensed under the same terms (section 5 of the license).