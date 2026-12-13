# Docker

smplFrm is distributed as a single Docker image that bundles the Django web server, Celery worker, and Celery beat scheduler. Only Redis is required as an external service.

## Quick Start

`smplfrm/smplfrm:latest` exists from v0.7.0 on. Until v0.7.0 is out, use `dke39vsh3gghs/smplfrm:v0.6.0` instead (see [Docker Hub](#docker-hub)).

```yaml
services:
    smpl_frm:
        image: smplfrm/smplfrm:latest
        restart: unless-stopped
        stop_grace_period: 40s
        ports:
          - "8321:8321"
        environment:
            - SMPL_FRM_LIBRARY_DIRS=/app/library
            - REDIS_HOST=cache
            - REDIS_PASSWORD=change-me
            - PYTHONUNBUFFERED=1
            - SMPL_FRM_STOP_TIMEOUT=35
        volumes:
            - /path/to/your/photos:/app/library
            - smplfrm-db:/app/src/smplfrm/db
        depends_on:
          - cache

    cache:
        image: redis:8.12.0-alpine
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

Browse to `http://localhost:8321`. The `smplfrm-db` volume keeps your settings when you update the image (see [Volume Mounts](#volume-mounts)).

## Architecture

On start, the entrypoint script first collects static files and runs database migrations. If either fails, the container exits. The version shown on the About page is written when the image is built: the release tag for releases, the short commit hash for `main` and PR images.

Only then does it start three processes:

1. **Celery worker** — processes background tasks (image caching, library scanning)
2. **Celery beat** — schedules periodic tasks
3. **Gunicorn** — serves the web UI and REST API

The entrypoint watches all three. If one of them exits, it stops the other two and the container exits with a non-zero code. The examples here set `restart: unless-stopped` on the smplFrm service, so Docker starts it again. Without a `restart:` policy the container stays stopped.

`docker stop` sends `SIGTERM` to all three. Gunicorn gives in-flight requests up to 30 seconds, and the Celery worker finishes its running tasks.

Stopping is bounded: after `SIGTERM`, the entrypoint waits up to `SMPL_FRM_STOP_TIMEOUT` seconds (default `8`) for all three, then sends `SIGKILL` to any still running. This applies both to `docker stop` and to the case where one process exits. The default stays under Docker's 10 second stop timeout, so a long library scan cannot keep a failed container from exiting and restarting. The examples here raise both so Gunicorn gets its full 30 seconds: `SMPL_FRM_STOP_TIMEOUT=35` with `stop_grace_period: 40s`. Keep `stop_grace_period` a few seconds above `SMPL_FRM_STOP_TIMEOUT`. With compose, nothing else is needed: `stop_grace_period` also sets the container's stop timeout, so a plain `docker stop` waits 40 seconds too. The shipped [docker/compose](https://github.com/rickyphewitt/smplFrm/tree/main/docker/compose) setup sets `SMPL_FRM_STOP_TIMEOUT` in `config.env`. With plain `docker run`, set both: `-e SMPL_FRM_STOP_TIMEOUT=35 --stop-timeout 40`.

## Volume Mounts

| Mount | Container Path | Description |
|-------|---------------|-------------|
| Photo library | `/app/library` | Your photo directories. Set `SMPL_FRM_LIBRARY_DIRS` to match. |
| Database | `/app/src/smplfrm/db` | SQLite database (`db.sqlite3`) for config, tasks, and plugin state. Without this mount a new, empty DB is created each time the container is recreated, so settings are lost on update. The [Quick Start](#quick-start) mounts it as the `smplfrm-db` volume. |

## Environment Variables

See [Environment Variables](Environment-Variables) for the full reference of all application, infrastructure, and plugin environment variables.

## Docker Hub

**Repo:** https://hub.docker.com/r/smplfrm/smplfrm

> **New image name.** Images move from `dke39vsh3gghs/smplfrm` to `smplfrm/smplfrm`, starting with the first release after v0.6.0. Until that release, `v0.6.0` and older exist only as `dke39vsh3gghs/smplfrm`: use that name in the commands here. The old name keeps getting the same tags for two more releases, so current setups keep working.

| Tag | Description |
|-----|-------------|
| `vX.Y.Z` | Releases, for example `v0.6.0`. Recommended for production. |
| `vX.Y` | Minor alias, pushed from the next release on. None exists yet. |
| `latest` | Newest release, from the next release on. |
| `main` | Newest commit on `main`, for testing. |

Releases before v0.5.0 use tags without the `v` (`0.4.0`).

Pull request images are in a separate repo, [`smplfrm/smplfrm-pr`](https://hub.docker.com/r/smplfrm/smplfrm-pr), tagged `pr-<number>`. Every PR to this repo gets one. They are for testing only and are deleted when the PR closes. Images from fork PRs are untrusted and are pushed only after a maintainer approves.

## Updating

Back up the database first. An update runs database migrations. A rollback needs this backup; older images are not tested against a migrated database.

1. Stop smplFrm and copy `db.sqlite3` out of the container:

   ```bash
   docker compose stop smpl_frm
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

Without a DB mount (see [Volume Mounts](#volume-mounts)), every update starts with an empty database and your settings are lost.

### Restore a backup

To put the copy back on the same version, restore it while smplFrm is stopped:

```bash
docker compose stop smpl_frm
docker compose cp ./db.sqlite3.bak smpl_frm:/app/src/smplfrm/db/db.sqlite3
docker compose start smpl_frm
```

To roll back to the old version, use the backup you took before the update:

1. In `compose.yaml`, set `image:` back to the old tag.
2. Restore the backup and recreate the container:

   ```bash
   docker compose stop smpl_frm
   docker compose cp ./db.sqlite3.bak smpl_frm:/app/src/smplfrm/db/db.sqlite3
   docker compose up -d
   ```

Use `up -d` here, not `start`. `start` runs the new image again, which migrates the restored database before you can switch.

If you mount a host folder, copy the file back into that folder instead, while smplFrm is stopped.

### Upgrade notes

#### 0.7.0

- New migrations `0014` to `0016` add photo tags and library filters. They run on first start.
- **Gallery is now the default theme.** The built-in presets (`smplFrm Default`, Info, Media, Minimal) switch to Gallery on first start. If your active config is one of these presets, your frame changes. This is the case if you never saved your own config. A config you saved yourself keeps its theme. To go back, pick Classic under Settings → Display → Theme, save, then reload the page. Saving makes your own copy of the preset, so Classic stays. In Gallery the settings icon is bottom-right, faint until you hover over it.
- Classic still works. It is deprecated, and its removal is planned for 1.0. Configs still set to Classic would then fall back to Gallery.
- New: library filters (Settings → Filters). They are off until you turn one on. Filter rules list only tags found by a library scan.
- A library scan runs each time the container starts. After the update it adds photos that were skipped before, reads tags, and reads photo dates again. When it finishes, the tag list is filled. If the list is still empty, or you add photos or change **Date From File Path** later, run **Rescan Library** on the Library tab.
- Photo file extensions now match in any case, so `.JPG` and `.jpeg` files are found. With your own `SMPL_FRM_IMAGE_FORMATS`, only the formats you listed are used.
- A photo with no EXIF date no longer stops the library scan. It is kept with no date. Dates now come from EXIF `DateTimeOriginal`, then `DateTimeDigitized`, then `DateTime`, then a `YYYY/MM` folder in the path.
- The container now exits when the web server, Celery worker or Celery beat stops. Set `restart: unless-stopped` on `smpl_frm` so Docker starts it again. Without it, the container stays stopped.
- New variable `SMPL_FRM_STOP_TIMEOUT` (default `8`) bounds how long the container waits on stop. To give the web server its full 30 seconds, set `SMPL_FRM_STOP_TIMEOUT=35` and `stop_grace_period: 40s`, as in the [Quick Start](#quick-start).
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

## Building from Source

```bash
docker build -f docker/images/Dockerfile -t smplfrm \
  --build-arg SMPL_FRM_VERSION=$(./scripts/generate_version.sh /dev/stdout) .
```

The build context is the repository root. The Dockerfile is at `docker/images/Dockerfile`.

The image has no `.git`, so the version on the About page comes from the `SMPL_FRM_VERSION` build arg. Without it the About page shows `unknown`. The script prints the release tag when HEAD is tagged, else the short commit hash, the same as CI. `make docker-run` sets it for you.
