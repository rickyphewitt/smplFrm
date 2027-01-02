# Docker

smplFrm is distributed as a single Docker image that holds the Django web server, Celery worker, and Celery beat scheduler. Run each as its own service from that image (below), or all three in one container. Only Redis is required as an external service.

## Quick Start

`smplfrm/smplfrm:latest` is the newest release (see [Docker Hub](#docker-hub)). The three-service setup below needs the release after v0.7.0. With v0.7.0 or older, drop the `command:` line and the `worker` and `beat` services: one container then runs all three. Docker Engine 25 or newer is needed for the image health check.

```yaml
# Shared by the three smplFrm services below.
x-smpl-frm: &smpl-frm
    image: smplfrm/smplfrm:latest
    restart: unless-stopped
    environment:
        - SMPL_FRM_LIBRARY_DIRS=/app/library
        - REDIS_HOST=cache
        - REDIS_PASSWORD=change-me
        - PYTHONUNBUFFERED=1
    volumes:
        - /path/to/your/photos:/app/library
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
        image: redis:8.12.2-alpine
        command: sh -c "redis-server --requirepass $$REDIS_PASSWORD"
        environment:
            - REDIS_PASSWORD=change-me
        restart: unless-stopped

volumes:
  smplfrm-db:
```

```bash
docker compose up -d
```

Browse to `http://localhost:8321`. The `smplfrm-db` volume keeps your settings when you update the image (see [Volume Mounts](#volume-mounts)). `docker compose ps` shows `smpl_frm` as `healthy` once it is ready.

The first time you tap the settings icon, smplFrm asks for a setup code. Read it with `docker compose logs smpl_frm` (the line that starts `Setup code:`), then enter it, an email address and a password (see [Logging in](Settings#logging-in)). Open smplFrm at the address you set in `SMPL_FRM_PROTOCOL`, `SMPL_FRM_HOST` and `SMPL_FRM_EXTERNAL_PORT`, and open it that way every time. With `https://` set, a visit over plain `http`, or by IP address while `SMPL_FRM_HOST` is a name, cannot log in or set up: the window shows `This address does not match the server's address setting. Open the address you set up.` Open the address you set up and start again.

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

> **Image name.** Images are published as `smplfrm/smplfrm` from v0.7.0 on. `v0.6.0` and older exist only as `dke39vsh3gghs/smplfrm`. The old name still gets copies of new tags for now, so current setups keep working. This stops in a later release, so switch to `smplfrm/smplfrm`.

| Tag | Description |
|-----|-------------|
| `vX.Y.Z` | Releases, for example `v0.7.0`. Recommended for production. |
| `vX.Y` | Minor alias, for example `v0.7`. Points to the newest patch release. |
| `latest` | Newest release. |
| `main` | Newest commit on `main`, for testing. |

Releases before v0.5.0 use tags without the `v` (`0.4.0`).

Pull request images are in a separate repo, [`smplfrm/smplfrm-pr`](https://hub.docker.com/r/smplfrm/smplfrm-pr), tagged `pr-<number>`. Every PR to this repo gets one. They are for testing only and are deleted when the PR closes. Images from fork PRs are untrusted and are pushed only after a maintainer approves.

## Updating

Back up the database first. An update runs database migrations. A rollback needs this backup; older images are not tested against a migrated database.

1. Stop smplFrm and copy `db.sqlite3` out of the container. Stop every service: the worker and beat write to the database too.

   ```bash
   docker compose stop
   docker compose cp smpl_frm:/app/src/smplfrm/db/db.sqlite3 ./db.sqlite3.bak
   ```

   If you mount a host folder instead of a named volume, copy `db.sqlite3` from that folder while smplFrm is stopped.
2. Pull the new image and start it:

   ```bash
   docker compose pull
   docker compose up -d
   ```

3. Check the logs: `docker compose logs smpl_frm`. Migrations run automatically on startup, before the web server starts. If one fails, the container exits.

Keep the backup until the new version works.

The file `db/secret_key` (smplFrm's own secret key, see [Environment Variables](Environment-Variables#infrastructure)) is optional to back up. If it is missing after a restore, smplFrm makes a new key, which only ends login sessions and a half-done Spotify sign-in.

Without a DB mount (see [Volume Mounts](#volume-mounts)), every update starts with an empty database and your settings are lost.

### Restore a backup

To put the copy back on the same version, restore it while smplFrm is stopped:

```bash
docker compose stop
docker compose cp ./db.sqlite3.bak smpl_frm:/app/src/smplfrm/db/db.sqlite3
docker compose start
```

To roll back to the old version, use the backup you took before the update:

1. In `compose.yaml`, set `image:` back to the old tag. For `v0.6.0` and older, also use the old name `dke39vsh3gghs/smplfrm`.
2. Restore the backup and recreate the container:

   ```bash
   docker compose stop
   docker compose cp ./db.sqlite3.bak smpl_frm:/app/src/smplfrm/db/db.sqlite3
   docker compose up -d
   ```

Use `up -d` here, not `start`. `start` runs the new image again, which migrates the restored database before you can switch.

If you mount a host folder, copy the file back into that folder instead, while smplFrm is stopped.

You do not need to restore `db/secret_key`; leave the file that is there.

### Upgrade notes

#### Next release

- New routes `GET /health` and `GET /ready`, and an image `HEALTHCHECK` (see [Health checks](#health-checks)). `docker ps` now shows `healthy` or `unhealthy`.
- The entrypoint takes a role: `web`, `worker` or `beat`. The [Quick Start](#quick-start) now runs them as three services. A setup with no `command:` keeps working as one container.
- The library is rescanned every night at 03:00 in `SMPL_FRM_TIMEZONE`, so new photos show up without a restart. It is on by default and needs beat running (the `beat` service, or one container with no role). Change or turn it off with `SMPL_FRM_LIBRARY_RESCAN_SCHEDULE` (see [Environment Variables](Environment-Variables#application)).
- **The Classic theme is removed.** New migration `0017` moves every config still set to Classic to Gallery on first start, so your frame shows Gallery and the settings icon moves to the bottom-right. `GET /api/v1/themes` no longer lists `classic`, and a config saved with `theme: "classic"` is refused. `SMPL_FRM_THEME=classic` now falls back to Gallery with a warning in the log. Going back to 0.7.0 keeps those configs on Gallery; pick Classic again there if you want it.
- **The library filter moves onto the config.** New migration `0020` moves the active filter and the Filtering switch onto the default config (the one Settings → Presets marks **Default**), even when that config is a built-in preset. Your frame keeps showing the same photos. Other configs start with no filter and Filtering off: set a filter on each config you use.
- **Filtering on with no filter on the default config now shows every photo.** Before, that setting showed no photos. After the upgrade the frame shows the whole library; activate a filter to narrow it again.
- **API: `PUT` and `POST /api/v1/configs` now need `library_filter_enabled` and the `library_filter` relationship.** Send `"library_filter_enabled": false` and `"relationships": {"library_filter": {"data": null}}` for every photo, or name a filter. A request without them answers `400 validation_error` or `400 library_filter_required`. The settings screen already sends it. `DELETE /api/v1/library_filters/{id}` answers `409 library_filter_in_use` while a config uses the filter. See [Config library filter](API#config-library-filter).
- **API: `library_filters` no longer sends `meta.count` on `rules`; count `data` instead.** Every relationship now carries `data` only.
- **Frame groups.** New migration `0021` adds frame groups. A group names a set of frames that all show one config; a frame with no group shows the default config. New routes: `PUT /api/v1/frames/{id}` edits a frame's name, description, device type, flags and group, and `/api/v1/frame_groups` creates, edits and deletes groups. The settings window's new **Frames** tab lists frames with their health and edits frames and groups; deleting a group asks first and moves its frames to the default config.
- **The built-in preset `smplFrm Default` is now `smplFrm`.** New migration `0022` renames it on first start. It keeps its settings, and the frames and groups that follow it keep following it. A config of yours already named `smplFrm` is renamed to `custom-smplFrm` first (or `custom-smplFrm-2`, `-3` when that name is taken), keeps its settings, and the log shows a warning line: `A config named 'smplFrm' already exists; renamed it to ...`.
- **New frames get flags by device type.** A TV starts with touch off; every other type starts with keep-awake and touch on. Frames registered earlier keep their flags.
- **Settings can edit any config.** The settings window has an **Editing** picker. It opens on the config the frame shows; pick another to change it. Picking links nothing. The Filters tab now changes the picked config's filter and Filtering switch; before, it always changed the default config. The screens now say **default config** where they said active config: the Presets tab shows **Default** and **Make default** instead of Active and Activate. The API keeps `is_active`.
- **Frames reload by themselves when their settings change.** A frame checks about once a minute and reloads at its next photo change; an open settings window holds the reload. A plugin is now on or off by the config each frame shows, so a group can show Spotify while the default config does not.
- **API: saving a preset can move its groups.** `POST /api/v1/configs` takes an optional `source_config` relationship naming the preset being copied; the copy takes the preset's active state, and every group on the preset moves to the copy. `DELETE /api/v1/configs/{id}` answers `409 config_in_use` while a group shows the config.
- **Login sessions and a user model of its own.** New migrations `accounts.0001` and `0023` add the user table and the tables for login sessions. New routes `POST /api/v1/login`, `POST /api/v1/logout`, `GET /api/v1/sessions` and `DELETE /api/v1/sessions/{id}`; no older route changes, and a frame still needs no login. Writes on these routes check that the address in the browser is the one set in `SMPL_FRM_PROTOCOL`, `SMPL_FRM_HOST` and `SMPL_FRM_EXTERNAL_PORT` (see [Environment Variables](Environment-Variables#choosing-smpl_frm_host)).
- **First-run setup.** New migrations `0024`, `0025` and `accounts.0002` add the table for it and the permission to administer smplFrm. While no account can log in, the `smpl_frm` log prints one line at each start: `Setup code: ...`. Read it with `docker compose logs smpl_frm`. A start makes a new code and the old one stops working; the code works until setup is finished. Setup is four API calls: `POST /api/v1/setups` (the code), `POST /api/v1/users` (an email address), `PUT /api/v1/passwords/{id}` (the first password) and `POST /api/v1/login`. The first account is put in the group `admin`, which holds the permission. New read routes: `GET /api/v1/users` and `GET /api/v1/users/{id}`. The settings window shows these steps: tap the settings icon and enter the code, an email address and a password, then log in. Five wrong codes within 15 minutes lock setup for 15 minutes. Starting the server again ends the lock and makes a new code, so you can always get in by restarting the container. After five wrong passwords in 15 minutes a user name is locked for 15 minutes. The settings window now asks for a login, but the routes you used before are not denied yet: a script still reads and changes everything without one, until a later release denies them.
- **Frames waiting for approval become active.** The migration `0025` makes every frame that is still pending active, whatever its age, so no screen stops showing photos. A blocked frame stays blocked and a removed frame is left alone. Finishing setup in a browser also approves that browser's pending frame.
- **Resetting a password from the host.** `docker compose exec --user smplfrm --workdir /app/src/smplfrm smpl_frm python manage.py reset_password <username>` asks for the new password twice, ends every session of that user and lifts a login lock on the name. It is the only way to reset a password when the old one is lost.
- **The Django admin site at `/admin/` is removed.** It was not used by smplFrm. Any account made with `createsuperuser` stays in an old table that nothing reads any more.
- **A secret key is made for each install.** While `DJANGO_SECRET_KEY` is unset or `change-me`, smplFrm makes its own key on first start and keeps it in `db/secret_key` in the database volume. An install that ran on the shipped key or `change-me` gets a new key at this upgrade: a half-done Spotify sign-in ends. Frames, settings and photos are not affected. A key you set yourself is used as it is.

#### 0.7.0

- New migrations `0014` to `0016` add photo tags and library filters. They run on first start.
- **Gallery is now the default theme.** The built-in presets (`smplFrm Default`, Info, Media, Minimal) switch to Gallery on first start. `smplFrm Default` is now called `smplFrm`. If your active config is one of these presets, your frame changes. This is the case if you never saved your own config. A config you saved yourself keeps its theme. To go back, pick Classic under Settings → Display → Theme, save, then reload the page. Saving makes your own copy of the preset, so Classic stays. In Gallery the settings icon is bottom-right, faint until you hover over it.
- Classic still works. It is deprecated, and its removal is planned for 1.0. Configs still set to Classic would then fall back to Gallery. (Classic was removed in the next release instead; see [Next release](#next-release).)
- New: library filters (Settings → Filters). They are off until you turn one on. Filter rules list only tags found by a library scan.
- A library scan runs each time the container starts. After the update it adds photos that were skipped before, reads tags, and reads photo dates again. When it finishes, the tag list is filled. If the list is still empty, or you add photos or change **Date From File Path** later, run **Rescan Library** on the Library tab.
- Photo file extensions now match in any case, so `.JPG` and `.jpeg` files are found. With your own `SMPL_FRM_IMAGE_FORMATS`, only the formats you listed are used.
- A photo with no EXIF date no longer stops the library scan. It is kept with no date. Dates now come from EXIF `DateTimeOriginal`, then `DateTimeDigitized`, then `DateTime`, then a `YYYY/MM` folder in the path.
- The container now exits when the web server, Celery worker or Celery beat stops. Set `restart: unless-stopped` on `smpl_frm` so Docker starts it again. Without it, the container stays stopped.
- New variable `SMPL_FRM_STOP_TIMEOUT` (default `8`) bounds how long the container waits on stop. To give the web server its full 30 seconds, set `SMPL_FRM_STOP_TIMEOUT=35` and `stop_grace_period: 40s` (see [One container](#one-container)).
- The image moved to `smplfrm/smplfrm`. `dke39vsh3gghs/smplfrm` still gets the same tags; this is planned for two more releases.
- The examples now use Redis `8.12.2-alpine` (was `7.4`). See the note below if you go back to Redis 7.4.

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
