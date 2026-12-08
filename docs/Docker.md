# Docker

smplFrm is distributed as a single Docker image that bundles the Django web server, Celery worker, and Celery beat scheduler. Only Redis is required as an external service.

## Quick Start

Until the first release after v0.6.0 is out, use `dke39vsh3gghs/smplfrm:latest` (see [Docker Hub](#docker-hub)).

```yaml
services:
    smpl_frm:
        image: smplfrm/smplfrm:latest
        ports:
          - "8321:8321"
        environment:
            - SMPL_FRM_LIBRARY_DIRS=/app/library
            - REDIS_HOST=cache
            - REDIS_PASSWORD=change-me
            - PYTHONUNBUFFERED=1
        volumes:
            - /path/to/your/photos:/app/library
        depends_on:
          - cache

    cache:
        image: redis:8.12.0-alpine
        command: sh -c "redis-server --requirepass $$REDIS_PASSWORD"
        environment:
            - REDIS_PASSWORD=change-me
        restart: always
```

```bash
docker compose up -d
```

Browse to `http://localhost:8321`.

## Architecture

On start, the entrypoint script first:

1. Writes the version file.
2. Collects static files and runs database migrations. If either fails, the container exits.

Only then does it start three processes:

1. **Celery worker** — processes background tasks (image caching, library scanning)
2. **Celery beat** — schedules periodic tasks
3. **Gunicorn** — serves the web UI and REST API

The entrypoint watches all three. If one of them exits, it stops the other two and the container exits with a non-zero code, so a `restart:` policy such as `unless-stopped` brings it back.

`docker stop` sends `SIGTERM` to all three. Gunicorn gives in-flight requests up to 30 seconds, and the Celery worker finishes its running tasks. Docker's default stop timeout is 10 seconds; raise it with `docker stop -t 40` or `stop_grace_period: 40s` in compose if you want the full 30 seconds.

## Volume Mounts

| Mount | Container Path | Description |
|-------|---------------|-------------|
| Photo library | `/app/library` | Your photo directories. Set `SMPL_FRM_LIBRARY_DIRS` to match. |
| Database | `/app/src/smplfrm/db` | SQLite database for persistent config, tasks, and plugin state. Optional — a new DB is created if not mounted. |

### Example with DB persistence

```yaml
services:
    smpl_frm:
        image: smplfrm/smplfrm:latest
        ports:
          - "8321:8321"
        environment:
            - SMPL_FRM_LIBRARY_DIRS=/app/library
            - REDIS_HOST=cache
            - REDIS_PASSWORD=change-me
            - PYTHONUNBUFFERED=1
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
        restart: always

volumes:
  smplfrm-db:
```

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

```bash
docker compose pull
docker compose up -d
```

Migrations run automatically on container startup.

Redis 7.4 cannot read data saved by Redis 8 ("Can't handle RDB format version"). If you keep Redis data in a volume and need to go back to Redis 7.4, remove that volume first. It holds only the image cache, which refills on demand, and queued background tasks, which are lost.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Container exits immediately | Check logs: `docker compose logs smpl_frm` |
| Redis connection refused | Ensure `REDIS_HOST` matches the Redis service name and `depends_on` is set. |
| Photos not showing | Verify the volume mount path and `SMPL_FRM_LIBRARY_DIRS` match. Check supported formats with `SMPL_FRM_IMAGE_FORMATS`. |
| Port already in use | Stop any local dev server or change the host port mapping. |

## Building from Source

```bash
docker build -f docker/images/Dockerfile -t smplfrm .
```

The build context is the repository root. The Dockerfile is at `docker/images/Dockerfile`.
