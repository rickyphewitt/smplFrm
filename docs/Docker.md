# Docker

smplFrm is distributed as a single Docker image that holds the Django web server, Celery worker, and Celery beat scheduler. Run each as its own service from that image (below), or all three in one container. Only Redis is required as an external service.

## Quick Start

This is the same `compose.yaml` as in the [README](https://github.com/rickyphewitt/smplFrm#docker-compose). The image tag is pinned; change it to upgrade (see [Upgrade](#upgrade)). Docker Engine 25 or newer is needed for the image health check.

Fill in the four values marked `Set me`:

| Value | What to put |
|-------|-------------|
| `/path/to/your/photos` | The folder with your photos. |
| `SMPL_FRM_HOST` | The name or IP of the machine running Docker, for example `192.168.1.20` or `frame.local`. Every screen must open this same name, for example `http://192.168.1.20:8321`. Any other name gets a 400 page. See [Choosing SMPL_FRM_HOST](Environment-Variables#choosing-smpl_frm_host). |
| `DJANGO_SECRET_KEY` | A new secret: `openssl rand -hex 32`. |
| `REDIS_PASSWORD` | Another new secret: `openssl rand -hex 32`. The `cache` service reads the same value. |

Use hex secrets: a `$` in `compose.yaml` starts a Compose variable, and the Redis password also goes into a `redis://` URL.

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

```bash
docker compose up -d
```

Browse to `http://<SMPL_FRM_HOST>:8321`. The `smplfrm-db` volume keeps your settings when you update the image (see [Volume Mounts](#volume-mounts)). Check `docker compose ps` again after a few minutes: `smpl_frm` should be `healthy` and `smpl_frm`, `worker` and `beat` all `running`. The first `healthy` can come before the worker and beat are up.

## Architecture

The entrypoint takes one optional argument, the role (`command:` in compose):

| Role | Runs |
|------|------|
| `web` | collect static files, migrate, then Gunicorn (web UI and REST API) |
| `worker` | Celery worker (image caching, library scanning) |
| `beat` | Celery beat (periodic tasks) |
| none | all three in one container |

Each role runs one process as the container's main process. If it exits, the container exits, and `restart: unless-stopped` starts only that service again. Only `web` migrates. `worker` and `beat` first wait for the database and for every migration to be applied, checking every 2 seconds, then start. A fresh install migrates in about 15 seconds; an upgrade on a slow machine can take minutes. After 5 minutes they exit, and `restart: unless-stopped` starts the wait again. Their logs say `Waiting for the web service to apply migrations` meanwhile. The image version shown on the About page is written when the image is built: the release tag for releases, the short commit hash for `main` and PR images.

### Health checks

| Route | 200 when | Else |
|-------|----------|------|
| `GET /health` | the web server answers (no database or Redis call) | no answer |
| `GET /ready` | database, migrations, Redis, worker and beat all pass | `503` |

A `503` names only the failed checks, for example `{"status": "unavailable", "failed": ["redis", "worker", "beat"]}`. The check names are `database`, `migrations`, `redis`, `worker` and `beat`. When Redis is down, `worker` and `beat` fail too, because their heartbeats are kept in Redis. Both routes need no login and are not rate-limited, so Docker can call them. Point an external monitor at `/health`: it is cheap. `/ready` reads the database and Redis on each call; it reuses its result for 2 seconds.

The worker writes a heartbeat to Redis about every 10 seconds, and beat writes one from its scheduler loop as often. The heartbeats are kept next to Celery's queue, so **Clear Cache** does not remove them. `/ready` fails `worker` or `beat` when the last one is more than 60 seconds old, or missing. That is six missed writes, so a short Redis reconnect or a slow tick does not trip it. For the first 60 seconds after the web server starts, `worker` and `beat` are not checked, so they have time to start and write their first heartbeat.

The image `HEALTHCHECK` calls `http://localhost:8321/ready` every 30 seconds with Python (the image has no `curl`). After 3 failures in a row the container shows `unhealthy`, so a stopped beat shows about 2 to 3 minutes later. `localhost` is always an allowed host, whatever `SMPL_FRM_HOST` is. The `worker` and `beat` roles serve no HTTP, so the Quick Start turns the check off for them (`healthcheck: disable: true`). With `docker run`, add `--no-healthcheck` for them. A dead or stuck worker or beat shows on `smpl_frm` instead.

Docker does not restart an `unhealthy` container. It restarts a container whose process exits.

### One container

Without a role, the entrypoint collects static files and runs migrations first. If either fails, the container exits. Only then does it start the worker, beat and Gunicorn. Drop the `worker` and `beat` services and the `command:` line to run this way. Set `SMPL_FRM_STOP_TIMEOUT=35` there (below).

The entrypoint watches all three. If one of them exits, it stops the other two and the container exits with a non-zero code. With `restart: unless-stopped`, Docker starts it again. Without a `restart:` policy the container stays stopped.

`docker stop` sends `SIGTERM` to all three. Gunicorn gives in-flight requests up to 30 seconds, and the Celery worker finishes its running tasks.

Stopping is bounded: after `SIGTERM`, the entrypoint waits up to `SMPL_FRM_STOP_TIMEOUT` seconds (default `8`) for all three, then sends `SIGKILL` to any still running. This applies both to `docker stop` and to the case where one process exits. The default stays under Docker's 10 second stop timeout, so a long library scan cannot keep a failed container from exiting and restarting. To give Gunicorn its full 30 seconds, raise both: `SMPL_FRM_STOP_TIMEOUT=35` with `stop_grace_period: 40s`. Keep `stop_grace_period` a few seconds above `SMPL_FRM_STOP_TIMEOUT`. With compose, nothing else is needed: `stop_grace_period` also sets the container's stop timeout, so a plain `docker stop` waits 40 seconds too. With plain `docker run`, set both: `-e SMPL_FRM_STOP_TIMEOUT=35 --stop-timeout 40`. With one role per container, `SMPL_FRM_STOP_TIMEOUT` is not used: `stop_grace_period` alone bounds the stop.

## Volume Mounts

| Mount | Container Path | Description |
|-------|---------------|-------------|
| Photo library | `/app/library` | Your photo directories. Set `SMPL_FRM_LIBRARY_DIRS` to match. |
| Database | `/app/src/smplfrm/db` | SQLite database (`db.sqlite3`) for config, tasks, and plugin state. Without this mount a new, empty DB is created each time the container is recreated, so settings are lost on update. The [Quick Start](#quick-start) mounts it as the `smplfrm-db` volume. |

## Environment Variables

See [Environment Variables](Environment-Variables) for the full reference of all application, infrastructure, and plugin environment variables.

## Docker Hub

**Repo:** https://hub.docker.com/r/smplfrm/smplfrm

`v0.6.0` and older exist only under the old name `dke39vsh3gghs/smplfrm`.

| Tag | Description |
|-----|-------------|
| `vX.Y.Z` | Releases, for example `v1.0.0`. Recommended for production. |
| `vX.Y` | Minor alias, for example `v1.0`. Points to the newest patch release. |
| `latest` | Newest release. |
| `main` | Newest commit on `main`, for testing. |

Releases before v0.5.0 use tags without the `v` (`0.4.0`).

Pull request images are in a separate repo, [`smplfrm/smplfrm-pr`](https://hub.docker.com/r/smplfrm/smplfrm-pr), tagged `pr-<number>`. Every PR to this repo gets one. They are for testing only and are deleted when the PR closes. Images from fork PRs are untrusted and are pushed only after a maintainer approves.

## Upgrade

An upgrade runs database migrations. [Back up](#backup-and-restore) the database first: a rollback needs that copy, and older images are not tested against a migrated database.

1. Read the [Upgrade notes](#upgrade-notes) for every release between yours and the new one. Each release on GitHub starts with them too.
2. In `compose.yaml`, set `image:` to the new tag, for example `smplfrm/smplfrm:v1.0.1`.
3. Pull the new image and start it:

   ```bash
   docker compose down
   docker compose pull
   docker compose up -d
   ```

   `docker compose down` keeps the `smplfrm-db` volume. Never add `-v`: that deletes the volume and your settings.
4. Check the logs: `docker compose logs smpl_frm`. The web service migrates on start, before the web server starts. If a migration fails, it exits. `worker` and `beat` wait for the migrations, then start. Check `docker compose ps` again after a few minutes: `smpl_frm` should be `healthy` and `smpl_frm`, `worker` and `beat` all `running`.

Keep the backup until the new version works.

Without a DB mount (see [Volume Mounts](#volume-mounts)), every update starts with an empty database and your settings are lost.

## Backup and restore

The database is one file, `db.sqlite3`, in the `smplfrm-db` volume. Copy it while every service is stopped: the worker and beat write to it too.

### Back up

```bash
docker compose stop
docker compose cp smpl_frm:/app/src/smplfrm/db/db.sqlite3 ./db.sqlite3.bak
docker compose start
```

If you mount a host folder instead of a named volume, copy `db.sqlite3` from that folder while smplFrm is stopped.

### Restore

To put the copy back on the same version:

```bash
docker compose stop
docker compose cp ./db.sqlite3.bak smpl_frm:/app/src/smplfrm/db/db.sqlite3
docker compose start
```

To roll back to the old version, use the backup you took before the upgrade:

1. Stop every service, before you edit `compose.yaml`:

   ```bash
   docker compose stop
   ```

   Stop first: once `worker` and `beat` are gone from the file, `docker compose stop` no longer stops them, and they would keep writing to the database.
2. In `compose.yaml`, set `image:` back to the old tag. For `v0.6.0` and older, also use the old name `dke39vsh3gghs/smplfrm`.
3. For `v0.7.0` and older, also remove the `command:` lines and the `worker` and `beat` services. Those images ignore `command:`, so one container runs all three.
4. Copy the backup in and recreate the containers:

   ```bash
   docker compose cp ./db.sqlite3.bak smpl_frm:/app/src/smplfrm/db/db.sqlite3
   docker compose up -d --remove-orphans
   ```

   `--remove-orphans` removes the `worker` and `beat` containers once their services are gone from `compose.yaml`.

Use `up -d` here, not `start`. `start` runs the new image again, which migrates the restored database before you can switch.

If you mount a host folder, copy the file back into that folder instead, while smplFrm is stopped.

## Upgrade notes

### 1.0.0

- New routes `GET /health` and `GET /ready`, and an image `HEALTHCHECK` (see [Health checks](#health-checks)). `docker ps` now shows `healthy` or `unhealthy`.
- The entrypoint takes a role: `web`, `worker` or `beat`. The [Quick Start](#quick-start) now runs them as three services. A setup with no `command:` keeps working as one container.
- The library is rescanned every night at 03:00 in `SMPL_FRM_TIMEZONE`, so new photos show up without a restart. It is on by default and needs beat running (the `beat` service, or one container with no role). Change or turn it off with `SMPL_FRM_LIBRARY_RESCAN_SCHEDULE` (see [Environment Variables](Environment-Variables#application)).
- **The Classic theme is removed.** New migration `0017` moves every config still set to Classic to Gallery on first start, so your frame shows Gallery and the settings icon moves to the bottom-right. `GET /api/v1/themes` no longer lists `classic`, and a config saved with `theme: "classic"` is refused. `SMPL_FRM_THEME=classic` now falls back to Gallery with a warning in the log. Going back to 0.7.0 keeps those configs on Gallery; pick Classic again there if you want it.
- The [Quick Start](#quick-start) now pins `smplfrm/smplfrm:v1.0.0` (was `latest`) and sets `SMPL_FRM_HOST`, `DJANGO_SECRET_KEY` and `REDIS_PASSWORD`. Set your own secrets.
- To roll back to `v0.7.0` or older, also remove the `command:` lines and the `worker` and `beat` services: one container runs all three (see [Restore](#restore)).

### 0.7.0

- New migrations `0014` to `0016` add photo tags and library filters. They run on first start.
- **Gallery is now the default theme.** The built-in presets (`smplFrm Default`, Info, Media, Minimal) switch to Gallery on first start. If your active config is one of these presets, your frame changes. This is the case if you never saved your own config. A config you saved yourself keeps its theme. To go back, pick Classic under Settings → Display → Theme, save, then reload the page. Saving makes your own copy of the preset, so Classic stays. In Gallery the settings icon is bottom-right, faint until you hover over it.
- Classic still works. It is deprecated, and its removal is planned for 1.0. Configs still set to Classic would then fall back to Gallery. (Classic was removed in 1.0.0; see [1.0.0](#100).)
- New: library filters (Settings → Filters). They are off until you turn one on. Filter rules list only tags found by a library scan.
- A library scan runs each time the container starts. After the update it adds photos that were skipped before, reads tags, and reads photo dates again. When it finishes, the tag list is filled. If the list is still empty, or you add photos or change **Date From File Path** later, run **Rescan Library** on the Library tab.
- Photo file extensions now match in any case, so `.JPG` and `.jpeg` files are found. With your own `SMPL_FRM_IMAGE_FORMATS`, only the formats you listed are used.
- A photo with no EXIF date no longer stops the library scan. It is kept with no date. Dates now come from EXIF `DateTimeOriginal`, then `DateTimeDigitized`, then `DateTime`, then a `YYYY/MM` folder in the path.
- The container now exits when the web server, Celery worker or Celery beat stops. Set `restart: unless-stopped` on `smpl_frm` so Docker starts it again. Without it, the container stays stopped.
- New variable `SMPL_FRM_STOP_TIMEOUT` (default `8`) bounds how long the container waits on stop. To give the web server its full 30 seconds, set `SMPL_FRM_STOP_TIMEOUT=35` and `stop_grace_period: 40s` (see [One container](#one-container)).
- The image moved to `smplfrm/smplfrm`. `dke39vsh3gghs/smplfrm` still gets the same tags; this is planned for two more releases.
- The examples now use Redis `8.12.0-alpine` (was `7.4`). See the note below if you go back to Redis 7.4.

Redis 7.4 cannot read data saved by Redis 8 ("Can't handle RDB format version"). If you keep Redis data in a volume and need to go back to Redis 7.4, remove that volume first. It holds only the image cache, which refills on demand, and queued background tasks, which are lost.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Container exits immediately | Check logs: `docker compose logs smpl_frm` |
| Redis connection refused | Ensure `REDIS_HOST` matches the Redis service name and `depends_on` is set. |
| Photos not showing | The frame shows "No photos found" with the folder it looks in. Verify the volume mount path and `SMPL_FRM_LIBRARY_DIRS` match, check that your files use a format in `SMPL_FRM_IMAGE_FORMATS` (default `jpg,jpeg,png`, any case), then run Settings → Library → Rescan. If it says "No photos match this filter", edit or turn off that filter under Settings → Filters. |
| Port already in use | Stop any local dev server or change the host port mapping. |
| Container shows `unhealthy` | Open `http://localhost:8321/ready`: the `failed` list names the checks. Check that service's logs, for example `docker compose logs beat`. |
| `worker` or `beat` logs `Waiting for the web service to apply migrations` | They wait until `smpl_frm` has migrated. Check `docker compose logs smpl_frm`: a failed migration stops it. |

## Building from Source

Building needs Docker Engine 25 or newer: the image `HEALTHCHECK` uses `--start-interval`.

```bash
docker build -f docker/images/Dockerfile -t smplfrm \
  --build-arg SMPL_FRM_VERSION=$(./scripts/generate_version.sh /dev/stdout) .
```

The build context is the repository root. The Dockerfile is at `docker/images/Dockerfile`.

The image has no `.git`, so the version on the About page comes from the `SMPL_FRM_VERSION` build arg. Without it the About page shows `unknown`. The script prints the release tag when HEAD is tagged, else the short commit hash, the same as CI. `make docker-run` sets it for you.
