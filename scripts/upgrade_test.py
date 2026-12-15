#!/usr/bin/env python3
"""Upgrade test: start an old smplFrm release, seed it, then upgrade it.

Runs one upgrade on this machine with Docker, the same way CI does:

1. Starts the old release with its own Redis, on a new named volume for the
   database. The library (mounted read-only) is a temporary copy of the
   sample photos in src/smplfrm/smplfrm/tests/library/ plus one more copy of
   a photo with an embedded keyword tag, so a library filter has a tag to
   match.
2. Seeds it over the API: a custom config made active, with non-default
   values (and theme=classic when the release has themes), a weather plugin
   setting, and, when the release has library filters, an active filter
   with one tag rule and filtering turned on. Waits for a library scan.
3. Stops the old release and starts the candidate image on the same volume
   and Redis, as one container or as web, worker and beat containers.
4. Waits for GET /ready to answer 200, and for the startup scan to finish.
5. Checks: no OperationalError, Traceback or "no such table" in the
   candidate's logs; the same config is active with the same values; the
   theme is kept while GET /api/v1/themes on the candidate still lists it,
   and is gallery once it does not (a retired theme); the plugin setting and the active filter are kept; the same
   photos are listed by GET /api/v1/images; the startup scan task is
   completed; every candidate container is still running.

On failure it prints the candidate's logs. It always removes what it
created (containers, network and volume, by exact name) unless --keep is
given. It never removes images.

Usage:
    python3 scripts/upgrade_test.py --from v0.6.0 --to smplfrm-local:latest
    python3 scripts/upgrade_test.py --from v0.7.0 --to smplfrm-local:latest --split

Only the standard library is used, so it runs with any Python 3.10+.
"""

import argparse
import json
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# Start releases, pinned by digest so a moved tag cannot change the test.
# v0.5.0 and v0.6.0 were only published under the old Docker Hub name.
# To add a release: add a line here and its name to the matrix in
# .github/workflows/docker.yml (see CONTRIBUTING.md).
START_IMAGES = {
    # dke39vsh3gghs/smplfrm:v0.5.0
    "v0.5.0": "dke39vsh3gghs/smplfrm@sha256:b06adc409745bf94c2b7572a6bb1fabbef23c577deb13a173532aea17554198f",
    # dke39vsh3gghs/smplfrm:v0.6.0
    "v0.6.0": "dke39vsh3gghs/smplfrm@sha256:33af4ece0450bf6066245ff3a00de080ef0347cc202607979d3fca872ec85dbb",
    # smplfrm/smplfrm:v0.7.0
    "v0.7.0": "smplfrm/smplfrm@sha256:f1d3bc0f52c23c755d10db9f8c376374bbbb5ebfe57f000b4ffab37ec06a9572",
}

# Same Redis as docker/compose/compose.yaml. redis:8.12.0-alpine
REDIS_IMAGE = (
    "redis@sha256:5af80107c1eeecb484a2269b80a26d12bfa6521787da4663bd9f19f60a163483"
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LIBRARY = REPO_ROOT / "src/smplfrm/smplfrm/tests/library"
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png"}

# Words that must not appear in the candidate's logs.
BAD_LOG_WORDS = ["OperationalError", "Traceback", "no such table"]

# A log record starts with a timestamp: Celery "[2026-12-15 03:51:12,143: ...",
# Django "2026-12-15 03:15:54,247 [INFO] ...", Gunicorn "[2026-12-15 ... +0000]".
# Other lines (a traceback) belong to the record above them.
RECORD_START = re.compile(r"^\[?\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}")

# Records allowed to hold a traceback because the cause is outside smplFrm.
# The worker refreshes the weather from Open-Meteo on every start, and a
# timeout there is logged with a traceback.
# shortcut: matched on the log text; drop this once the weather task logs a
# network failure without a traceback.
ALLOWED_RECORDS = [
    re.compile(
        r"Task refresh_weather\[[^\]]*\] raised unexpected: OpenMeteoConnectionError\("
    ),
]

# Non-default values seeded into the custom config. Every release since
# v0.5.0 has these fields.
CUSTOM_CONFIG = {
    "display_clock": False,
    "image_refresh_interval": 45000,
    "image_transition_interval": 4000,
    "image_zoom_effect": False,
    "image_transition_type": "fade",
    "image_cache_timeout": 600,
    "image_fill_mode": "border",
    "timezone": "Europe/Berlin",
    "plugins": ["weather"],
}
WEATHER_SETTINGS = {
    "coords": "52.52,13.40",
    "temp_unit": "C",
    "precip_unit": "mm",
    "windspeed_unit": "kmh",
}

JSONAPI = "application/vnd.api+json"

# Seeded on releases that have themes. A retired theme's configs move to
# DEFAULT_THEME.
SEEDED_THEME = "classic"
DEFAULT_THEME = "gallery"

# The keyword written into the tagged copy (XMP dc:subject), and that copy's
# file name.
TAG = "upgrade-test"
TAGGED_PHOTO = "tagged-upgrade-test.jpg"
XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
XMP_PACKET = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/">'
    f"<dc:subject><rdf:Bag><rdf:li>{TAG}</rdf:li></rdf:Bag></dc:subject>"
    "</rdf:Description></rdf:RDF></x:xmpmeta>"
).encode()


class UpgradeFailed(Exception):
    pass


def log(msg):
    print(f"[upgrade-test {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def exists(kind, name):
    return (
        subprocess.run(
            ["docker", kind, "inspect", name], capture_output=True
        ).returncode
        == 0
    )


def docker(*args, check=True):
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise UpgradeFailed(f"docker {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


class Api:
    """JSON:API calls to one container's published port.

    The app only answers to localhost (SMPL_FRM_HOST), so the request goes
    to 127.0.0.1 with a Host header of localhost.
    """

    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.host = f"localhost:{port}"

    def call(self, method, path, body=None, timeout=10):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Host": self.host, "Accept": JSONAPI, "Content-Type": JSONAPI},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw.decode(errors="replace")

    def ok(self, method, path, body=None):
        status, doc = self.call(method, path, body)
        if status >= 300:
            raise UpgradeFailed(f"{method} {path} returned {status}: {doc}")
        return doc

    def all(self, path):
        """Every resource of a paginated list."""
        items, page = [], 1
        sep = "&" if "?" in path else "?"
        while True:
            doc = self.ok("GET", f"{path}{sep}page%5Bnumber%5D={page}")
            items += doc["data"]
            if not (doc.get("links") or {}).get("next"):
                return items
            page += 1


def expected_theme(seeded, listed):
    """The theme the upgraded config should have, and why.

    A theme the new image still lists must be kept. A theme it no longer
    lists has been retired, and its migration moves configs to the default
    theme, gallery.
    """
    if seeded in listed:
        return (
            seeded,
            f"{seeded!r} is still listed by the new image, so it must be kept",
        )
    return (
        DEFAULT_THEME,
        f"{seeded!r} is not listed by the new image, so it must become {DEFAULT_THEME!r}",
    )


def log_records(text):
    """Split log text into records, each with its traceback lines."""
    records, current = [], []
    for line in text.splitlines():
        if RECORD_START.match(line) and current:
            records.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        records.append("\n".join(current))
    return records


def count_bad_words(streams):
    """Count BAD_LOG_WORDS in the log streams, skipping ALLOWED_RECORDS.

    Returns the counts and the first line of each record that was skipped.
    """
    counts = dict.fromkeys(BAD_LOG_WORDS, 0)
    allowed = []
    for stream in streams:
        for record in log_records(stream):
            if any(p.search(record) for p in ALLOWED_RECORDS):
                allowed.append(record.splitlines()[0])
                continue
            for word in BAD_LOG_WORDS:
                counts[word] += record.count(word)
    return counts, allowed


def build_library():
    """Copy the sample photos to a new temporary directory and add a tagged copy.

    The tagged copy is the first photo with an XMP packet in a new APP1
    segment right after the JPEG start marker, where Pillow reads it.
    The container runs as another user, so everything is made world-readable.
    """
    root = Path(tempfile.mkdtemp(prefix="smplfrm-upgrade-library-"))
    photos = sorted(f for f in LIBRARY.rglob("*") if f.suffix.lower() in PHOTO_SUFFIXES)
    for photo in photos:
        dest = root / photo.relative_to(LIBRARY)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(photo, dest)
    jpeg = next(p for p in photos if p.suffix.lower() in (".jpg", ".jpeg")).read_bytes()
    segment = XMP_HEADER + XMP_PACKET
    (root / TAGGED_PHOTO).write_bytes(
        jpeg[:2]
        + b"\xff\xe1"
        + struct.pack(">H", len(segment) + 2)
        + segment
        + jpeg[2:]
    )
    for path in [root, *root.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)
    return root, len(photos) + 1


def wait_for(what, check, timeout, interval=2):
    """Call check() until it returns a truthy value or timeout seconds pass."""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except OSError as e:  # not listening yet, or reset while starting
            last = e
        time.sleep(interval)
    raise UpgradeFailed(
        f"timed out after {timeout}s waiting for {what}"
        + (f" ({last})" if last else "")
    )


class UpgradeTest:
    def __init__(self, start, candidate, split, prefix, timeout):
        self.start = start
        self.old_image = START_IMAGES[start]
        self.candidate = candidate
        self.split = split
        self.timeout = timeout
        self.p = prefix
        self.net = f"{prefix}-net"
        self.volume = f"{prefix}-db"
        self.redis = f"{prefix}-redis"
        self.old = f"{prefix}-old"
        if split:
            self.new = [f"{prefix}-web", f"{prefix}-worker", f"{prefix}-beat"]
        else:
            self.new = [f"{prefix}-app"]
        self.containers = [self.redis, self.old, *self.new]
        self.redis_password = secrets.token_hex(16)
        self.seeded = {}
        self.timings = {}
        self.owned = False
        self.library = None
        self.photo_count = 0

    # -- resources ---------------------------------------------------------

    def check_names_free(self):
        taken = [(kind, name) for kind, name in self.resources() if exists(kind, name)]
        if taken:
            names = ", ".join(f"{kind} {name}" for kind, name in taken)
            raise UpgradeFailed(
                f"{names} already exist; remove them or pick another --name"
            )
        # From here on every name is this run's own, so cleanup may remove it.
        self.owned = True
        self.library, self.photo_count = build_library()

    def resources(self):
        return [("container", n) for n in self.containers] + [
            ("network", self.net),
            ("volume", self.volume),
        ]

    def cleanup(self):
        if not self.owned:
            return
        for name in self.containers:
            docker("rm", "-f", "-v", name, check=False)
        docker("network", "rm", self.net, check=False)
        docker("volume", "rm", self.volume, check=False)
        if self.library:
            shutil.rmtree(self.library, ignore_errors=True)
        log(
            f"removed containers {', '.join(self.containers)}, network {self.net}, volume {self.volume}"
        )

    def run_app(self, name, image, role=None, publish=True):
        args = [
            "run",
            "-d",
            "--name",
            name,
            "--network",
            self.net,
            "-e",
            "REDIS_HOST=cache",
            "-e",
            f"REDIS_PASSWORD={self.redis_password}",
            "-e",
            "PYTHONUNBUFFERED=1",
            "-e",
            "DJANGO_SECRET_KEY=upgrade-test-only",
            "-v",
            f"{self.library}:/app/library:ro",
            "-v",
            f"{self.volume}:/app/src/smplfrm/db",
        ]
        if publish:
            args += ["-p", "127.0.0.1::8321"]
        if role in ("worker", "beat"):
            # They serve no HTTP; the image HEALTHCHECK is for web only.
            args.append("--no-healthcheck")
        args.append(image)
        if role:
            args.append(role)
        docker(*args)
        if not publish:
            return None
        port = docker("port", name, "8321/tcp").splitlines()[0].rsplit(":", 1)[1]
        return Api(port)

    # -- phases ------------------------------------------------------------

    def pull_old(self):
        # Pulled on its own so the time it takes is not counted as start-up.
        docker("pull", "-q", self.old_image)

    def start_old(self):
        docker("network", "create", self.net)
        docker("volume", "create", self.volume)
        docker(
            "run",
            "-d",
            "--name",
            self.redis,
            "--network",
            self.net,
            "--network-alias",
            "cache",
            REDIS_IMAGE,
            "redis-server",
            "--requirepass",
            self.redis_password,
        )
        log(f"starting {self.start} ({self.old_image})")
        api = self.run_app(self.old, self.old_image)
        wait_for(
            f"{self.start} API",
            lambda: api.call("GET", "/api/v1/configs")[0] == 200,
            self.timeout,
        )
        return api

    def scan_old(self, api):
        """Start a library scan and wait until it is completed.

        Old releases run their startup scan before migrations finish on a new
        database, so it can fail; this scan runs once the API is up.
        """
        expected = self.photo_count
        status, doc = api.call(
            "POST",
            "/api/v1/tasks",
            {"data": {"type": "rescan_library_tasks", "attributes": {}}},
        )
        if status not in (201, 409):  # 409: a scan is already pending or running
            raise UpgradeFailed(
                f"could not start a scan on {self.start}: {status} {doc}"
            )

        def scanned():
            tasks = api.all("/api/v1/tasks")
            done = [
                t
                for t in tasks
                if t["type"] == "rescan_library_tasks"
                and t["attributes"]["status"] == "completed"
            ]
            return done and len(api.all("/api/v1/images")) == expected

        wait_for(
            f"the {self.start} scan to list {expected} photos", scanned, self.timeout
        )

    def seed(self, api):
        attrs = dict(CUSTOM_CONFIG, is_active=True)
        presets = api.all("/api/v1/configs")
        has_theme = "theme" in presets[0]["attributes"]
        if has_theme:
            attrs["theme"] = SEEDED_THEME
        config = api.ok(
            "POST",
            "/api/v1/configs",
            {"data": {"type": "configs", "attributes": attrs}},
        )["data"]
        self.seeded["config"] = config
        log(f"seeded config {config['id']} {config['attributes']['name']}")

        weather = next(
            p
            for p in api.all("/api/v1/plugins")
            if p["attributes"]["name"] == "weather"
        )
        api.ok(
            "PUT",
            f"/api/v1/plugins/{weather['id']}",
            {
                "data": {
                    "type": "plugins",
                    "id": weather["id"],
                    "attributes": {"settings": WEATHER_SETTINGS},
                }
            },
        )
        self.seeded["weather_id"] = weather["id"]

        if api.call("GET", "/api/v1/library_filters")[0] == 200:
            self.seed_filter(api)

        self.seeded["images"] = sorted(
            i["attributes"]["file_name"] for i in api.all("/api/v1/images")
        )
        self.seeded["task_ids"] = {t["id"] for t in api.all("/api/v1/tasks")}
        log(
            f"{self.start} lists {len(self.seeded['images'])} photos: {', '.join(self.seeded['images'])}"
        )

    def seed_filter(self, api):
        tags = [
            t
            for t in api.all("/api/v1/tags")
            if t["attributes"].get("value", "").lower() == TAG
        ]
        if not tags:
            raise UpgradeFailed(
                f"{self.start} did not find the tag {TAG!r} in {TAGGED_PHOTO}"
            )
        tag = tags[0]
        flt = api.ok(
            "POST",
            "/api/v1/library_filters",
            {
                "data": {
                    "type": "library_filters",
                    "attributes": {"name": "upgrade-test", "description": "seeded"},
                }
            },
        )["data"]
        api.ok(
            "POST",
            "/api/v1/library_filter_rules",
            {
                "data": {
                    "type": "tag_library_filter_rules",
                    "relationships": {
                        "library_filter": {
                            "data": {"type": "library_filters", "id": flt["id"]}
                        },
                        "tag": {"data": {"type": "tags", "id": tag["id"]}},
                    },
                }
            },
        )
        api.ok(
            "PUT",
            f"/api/v1/library_filters/{flt['id']}",
            {
                "data": {
                    "type": "library_filters",
                    "id": flt["id"],
                    "attributes": {
                        "name": "upgrade-test",
                        "description": "seeded",
                        "is_active": True,
                    },
                }
            },
        )
        settings = api.all("/api/v1/library_filter_settings")[0]
        api.ok(
            "PUT",
            f"/api/v1/library_filter_settings/{settings['id']}",
            {
                "data": {
                    "type": "library_filter_settings",
                    "id": settings["id"],
                    "attributes": {"enabled": True},
                }
            },
        )
        self.seeded["filter"] = {"id": flt["id"], "tag": tag["id"]}
        log(f"seeded active library filter {flt['id']} on tag {TAG}, filtering on")

    def stop_old(self):
        docker("stop", "-t", "10", self.old)
        docker("rm", self.old)
        log(f"stopped {self.start}")

    def start_candidate(self):
        log(
            f"starting candidate {self.candidate} ({'web, worker, beat' if self.split else 'all-in-one'})"
        )
        if self.split:
            api = self.run_app(self.new[0], self.candidate, role="web")
            self.run_app(self.new[1], self.candidate, role="worker", publish=False)
            self.run_app(self.new[2], self.candidate, role="beat", publish=False)
        else:
            api = self.run_app(self.new[0], self.candidate)

        def ready():
            status, doc = api.call("GET", "/ready", timeout=5)
            return status == 200 and doc

        doc = wait_for("GET /ready to answer 200", ready, self.timeout)
        log(f"/ready: {doc}")
        return api

    def wait_startup_scan(self, api):
        def finished():
            new = [
                t
                for t in api.all("/api/v1/tasks")
                if t["type"] == "rescan_library_tasks"
                and t["id"] not in self.seeded["task_ids"]
            ]
            states = {t["attributes"]["status"] for t in new}
            if "failed" in states:
                raise UpgradeFailed(f"startup scan failed: {new}")
            return "completed" in states

        wait_for("the startup scan task to be completed", finished, self.timeout)

    # -- checks ------------------------------------------------------------

    def check(self, api):
        problems = []

        configs = api.all("/api/v1/configs")
        active = [c for c in configs if c["attributes"]["is_active"]]
        want = self.seeded["config"]
        if [c["id"] for c in active] != [want["id"]]:
            problems.append(
                f"active config is {[c['id'] for c in active]}, want {want['id']}"
            )
        else:
            got = active[0]["attributes"]
            for key, value in want["attributes"].items():
                if key == "theme":
                    continue
                if got.get(key) != value:
                    problems.append(f"config {key} is {got.get(key)!r}, want {value!r}")
            if "theme" in want["attributes"]:
                theme_ids = {t["id"] for t in api.all("/api/v1/themes")}
                want_theme, reason = expected_theme(
                    want["attributes"]["theme"], theme_ids
                )
                log(f"theme check: {reason}")
                if got.get("theme") != want_theme:
                    problems.append(
                        f"config theme is {got.get('theme')!r}, want {want_theme!r}"
                    )

        weather = api.ok("GET", f"/api/v1/plugins/{self.seeded['weather_id']}")["data"]
        if weather["attributes"]["settings"] != WEATHER_SETTINGS:
            problems.append(
                f"weather settings are {weather['attributes']['settings']}, want {WEATHER_SETTINGS}"
            )

        if "filter" in self.seeded:
            flt = self.seeded["filter"]
            active_filters = [
                f["id"]
                for f in api.all("/api/v1/library_filters")
                if f["attributes"]["is_active"]
            ]
            if active_filters != [flt["id"]]:
                problems.append(
                    f"active library filter is {active_filters}, want {flt['id']}"
                )
            rules = api.all(
                f"/api/v1/library_filter_rules?filter%5Blibrary_filter%5D={flt['id']}"
            )
            rule_tags = [r["relationships"]["tag"]["data"]["id"] for r in rules]
            if rule_tags != [flt["tag"]]:
                problems.append(
                    f"filter rules point at tags {rule_tags}, want {[flt['tag']]}"
                )
            if not api.all("/api/v1/library_filter_settings")[0]["attributes"][
                "enabled"
            ]:
                problems.append("library filtering is off, want on")

        images = sorted(i["attributes"]["file_name"] for i in api.all("/api/v1/images"))
        if images != self.seeded["images"]:
            problems.append(
                f"GET /api/v1/images lists {images}, want {self.seeded['images']}"
            )

        status, doc = api.call("GET", "/ready", timeout=5)
        if status != 200:
            problems.append(f"/ready answered {status}: {doc}")

        for name in self.new:
            state = json.loads(docker("inspect", "--format", "{{json .State}}", name))
            if not state["Running"] or state["Restarting"]:
                problems.append(f"container {name} is not running: {state['Status']}")

        for name in self.new:
            result = subprocess.run(
                ["docker", "logs", name], capture_output=True, text=True
            )
            # Docker keeps stdout and stderr apart; joining them would break
            # up records, so each is read on its own.
            counts, allowed = count_bad_words([result.stdout, result.stderr])
            for header in allowed:
                log(f"allowed in {name} logs: {header}")
            for word, count in counts.items():
                if count:
                    problems.append(f"{count} x {word!r} in {name} logs")

        return problems

    def logs(self, name):
        result = subprocess.run(
            ["docker", "logs", name], capture_output=True, text=True
        )
        return result.stdout + result.stderr

    def fail(self, message):
        for name in self.new:
            if exists("container", name):
                print(
                    f"\n----- docker logs {name} -----\n{self.logs(name)}----- end {name} -----",
                    flush=True,
                )
        log(f"FAIL {self.start} -> candidate: {message}")
        return 1

    def timed(self, label, func, *args):
        began = time.monotonic()
        result = func(*args)
        self.timings[label] = round(time.monotonic() - began)
        return result

    def run(self):
        began = time.monotonic()
        self.check_names_free()
        self.timed("pull old", self.pull_old)
        old_api = self.timed("start old", self.start_old)
        self.timed("old scan", self.scan_old, old_api)
        self.timed("seed", self.seed, old_api)
        self.timed("stop old", self.stop_old)
        api = self.timed("candidate ready", self.start_candidate)
        self.timed("startup scan", self.wait_startup_scan, api)
        problems = self.check(api)
        total = round(time.monotonic() - began)
        timings = ", ".join(f"{k} {v}s" for k, v in self.timings.items())
        if problems:
            return self.fail("; ".join(problems))
        mode = "split web/worker/beat" if self.split else "all-in-one"
        log(f"PASS {self.start} -> candidate ({mode}) in {total}s ({timings})")
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--from",
        dest="start",
        required=True,
        choices=sorted(START_IMAGES),
        help="release to upgrade from",
    )
    parser.add_argument(
        "--to",
        dest="candidate",
        required=True,
        help="candidate image, for example smplfrm-local:latest",
    )
    parser.add_argument(
        "--split",
        action="store_true",
        help="run the candidate as web, worker and beat containers",
    )
    parser.add_argument(
        "--name", help="prefix for the containers, network and volume this run creates"
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="seconds to wait for each step (default 300)",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="leave the containers, network and volume in place",
    )
    args = parser.parse_args()

    mode = "split" if args.split else "aio"
    prefix = args.name or f"smplfrm-upgrade-{args.start.replace('.', '-')}-{mode}"
    test = UpgradeTest(args.start, args.candidate, args.split, prefix, args.timeout)
    try:
        return test.run()
    except UpgradeFailed as e:
        return test.fail(str(e))
    finally:
        if args.keep:
            log(
                f"kept containers {', '.join(test.containers)}, network {test.net}, volume {test.volume}"
            )
        else:
            test.cleanup()


if __name__ == "__main__":
    sys.exit(main())
