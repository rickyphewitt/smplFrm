"""Gunicorn settings, read from the working directory by default.

Used by `make run-gunicorn` and docker/images/entrypoint.sh, so the flags live
in one place. Values are unchanged from the former Makefile flags.
https://docs.gunicorn.org/en/stable/settings.html
"""

import os
import time

# Start of the web server, read by GET /ready (smplfrm/services/
# health_service.py) for its startup grace. Set here, in the master process,
# so every worker it forks shares one start time; a worker's own import time
# would reopen the grace each time a new worker serves its first request.
os.environ.setdefault("SMPL_FRM_WEB_STARTED_AT", str(time.time()))

bind = "0.0.0.0:8321"
# Gunicorn's suggested (2 x cores) + 1, kept between 2 and 8 workers.
# os.cpu_count() returns None when the count is unknown; assume one core.
workers = max(2, min(8, 2 * (os.cpu_count() or 1) + 1))
# Time workers get to finish in-flight requests after SIGTERM. Idle workers
# exit at once. In Docker the entrypoint sends SIGKILL after
# SMPL_FRM_STOP_TIMEOUT (default 8 s); the shipped compose file sets it to
# 35 s with `stop_grace_period: 40s` to allow the full 30 s.
graceful_timeout = 30
# A worker silent for this long is killed and restarted. 30 s is a sane
# default with no measured basis; raise it if long requests time out.
timeout = 30
