"""Gunicorn settings, read from the working directory by default.

Used by `make run-gunicorn` and docker/images/entrypoint.sh, so the flags live
in one place. Values are unchanged from the former Makefile flags.
https://docs.gunicorn.org/en/stable/settings.html
"""

import os

bind = "0.0.0.0:8321"
# Gunicorn's suggested (2 x cores) + 1, kept between 2 and 8 workers.
workers = max(2, min(8, 2 * os.cpu_count() + 1))
# Time workers get to finish in-flight requests after SIGTERM. Idle workers
# exit at once. Docker's default stop timeout is 10 s; give it more
# (`docker stop -t 40`, compose `stop_grace_period`) to allow the full 30 s.
graceful_timeout = 30
timeout = 30
