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
   With --active-preset the custom config is saved but the built-in
   "smplFrm Default" preset is made active instead, like a user who never
   saved a config. That preset is now called "smplFrm".
3. Stops the old release and starts the candidate image on the same volume
   and Redis, as one container or as web, worker and beat containers.
4. Waits for GET /ready to answer 200, and for the startup scan to finish.
5. Checks: no OperationalError, Traceback or "no such table" in the
   candidate's logs; the same config is active and keeps the seeded values;
   the theme is kept while GET /api/v1/themes on the candidate still lists
   it, and is gallery once it does not (a retired theme); an active
   built-in preset ends on gallery; the built-in "smplFrm Default" preset is
   renamed "smplFrm", keeping its id, and no config is left with the old
   name; the seeded plugin settings and the
   active filter are kept, and the active config links that filter when the
   candidate has config filters; GET /api/v1/images lists the same photos, with
   the filter on and with it off; the startup scan task is completed;
   GET /health and GET /ready answer 200, Docker reports the web container
   healthy, and every candidate container is still running.

A start image can also be given by name with --from-image instead of --from,
for a build that no release tag holds. That run, the frame run, also seeds two
frames in the old install (two page loads with no cookie, each of which makes
a frame and sets its own cookie), upgrades, and checks that each cookie still
reads the same photos from GET /api/v1/images and that both frames are active.
It is how the upgrade is shown to keep every screen that was showing photos.

On failure it prints the candidate's logs. It always removes what it
created (containers, network and volume, by exact name) unless --keep is
given. It never removes images.

Usage:
    python3 scripts/upgrade_test.py --from v0.6.0 --to smplfrm-local:latest
    python3 scripts/upgrade_test.py --from v0.7.0 --to smplfrm-local:latest --split
    python3 scripts/upgrade_test.py --from v0.6.0 --to smplfrm-local:latest --active-preset
    python3 scripts/upgrade_test.py --from-image smplfrm-start:local --to smplfrm-local:latest

The containers cannot reach the weather API (api.open-meteo.com points to
their own loopback address), so the test makes no real weather request.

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

# Same Redis as docker/compose/compose.yaml. redis:8.12.2-alpine
REDIS_IMAGE = (
    "redis@sha256:7c001f908c1ff6b7cb87fabf75dce17abea4de0f4a4a1e26d94a43a7c2a4ddb2"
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
# Each entry is (first line, last line of its own traceback). The first
# pattern is matched against the record's first line only. Lines after the
# last line that matches the second pattern are still checked, so a later
# traceback with no timestamp of its own is not hidden.
# The worker refreshes the weather on every start and whenever the weather
# settings are saved. The containers cannot reach Open-Meteo (see
# WEATHER_HOST), so that refresh fails with a connection error, which is
# logged with a traceback. Any other Open-Meteo error, such as a rate limit,
# means a real request got out, and still fails the test.
# shortcut: matched on the log text; drop this once the weather task logs a
# network failure without a traceback.
ALLOWED_RECORDS = [
    (
        re.compile(
            r"Task refresh_weather\[[^\]]*\] raised unexpected: "
            r"OpenMeteoConnectionError\("
        ),
        re.compile(r"^open_meteo\.exceptions\.OpenMeteoConnectionError\b"),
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
# The weather API host. Every smplFrm container maps it to its own loopback
# address (docker run --add-host), where nothing listens on port 443, so a
# request is refused at once and never leaves the machine. Old releases
# cannot be changed, and the shared CI runners hit Open-Meteo's daily limit.
WEATHER_HOST = "api.open-meteo.com"
WEATHER_SETTINGS = {
    "coords": "52.52,13.40",
    "temp_unit": "C",
    "precip_unit": "mm",
    "windspeed_unit": "kmh",
}

# Seeded config values the candidate may change on purpose, as
# (key, old value, new value). Add one when a migration retires a value,
# with a comment saying why. The theme is not listed here: expected_theme
# decides it from the themes the candidate lists.
CONFIG_EXCEPTIONS: list[tuple] = []

# The built-in preset as the start releases name it, and as the candidate
# renames it. --active-preset makes it the active config.
PRESET_NAME = "smplFrm Default"
RENAMED_PRESET_NAME = "smplFrm"

# Docker Hub pulls from shared CI runners fail now and then: try this many
# times, waiting PULL_BACKOFF seconds times the try number in between.
PULL_TRIES = 3
PULL_BACKOFF = 5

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


def redact(args):
    """The docker arguments as one string, with the Redis password hidden."""
    out, hide_next = [], False
    for arg in args:
        if hide_next:
            out.append("***")
            hide_next = False
        elif arg.startswith("REDIS_PASSWORD="):
            out.append("REDIS_PASSWORD=***")
        else:
            out.append(arg)
            hide_next = arg == "--requirepass"
    return " ".join(out)


def docker(*args, check=True):
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise UpgradeFailed(f"docker {redact(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def pull(image, tries=PULL_TRIES, backoff=PULL_BACKOFF, sleep=time.sleep):
    """docker pull, tried again after a short wait when it fails."""
    for attempt in range(1, tries + 1):
        try:
            return docker("pull", "-q", image)
        except UpgradeFailed as e:
            if attempt == tries:
                raise
            log(f"pull {image} failed (try {attempt} of {tries}): {e}")
            sleep(backoff * attempt)


FRAME_COOKIE = "smplfrm_frame"


def cookies_set(set_cookie_headers):
    """{name: value} of the cookies in a list of Set-Cookie header values."""
    found = {}
    for header in set_cookie_headers:
        pair = header.split(";", 1)[0]
        name, _, value = pair.partition("=")
        found[name.strip()] = value.strip()
    return found


def photo_list_problems(label, got, want):
    """What is wrong with the photos one frame reads, as a list.

    ``got`` and ``want`` are sorted file names: what the frame lists now, and
    what it listed before the upgrade. A frame that was reading photos must
    still read the same ones.
    """
    if got != want:
        return [f"{label} lists {got}, want {want}"]
    return []


class Api:
    """JSON:API calls to one container's published port.

    The app only answers to localhost (SMPL_FRM_HOST), so the request goes
    to 127.0.0.1 with a Host header of localhost.
    """

    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.host = f"localhost:{port}"

    def call(self, method, path, body=None, timeout=10, cookie=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Host": self.host, "Accept": JSONAPI, "Content-Type": JSONAPI}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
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

    def page_cookies(self, path="/", timeout=10):
        """The cookies a page load sets, as {name: value}.

        The frame page registers a frame for a browser that sends no cookie
        and answers with that frame's own cookie.
        """
        req = urllib.request.Request(
            self.base + path, headers={"Host": self.host}, method="GET"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            return cookies_set(resp.headers.get_all("Set-Cookie") or [])

    def ok(self, method, path, body=None, cookie=None):
        status, doc = self.call(method, path, body, cookie=cookie)
        if status >= 300:
            raise UpgradeFailed(f"{method} {path} returned {status}: {doc}")
        return doc

    def all(self, path, cookie=None):
        """Every resource of a paginated list."""
        items, page = [], 1
        sep = "&" if "?" in path else "?"
        while True:
            doc = self.ok("GET", f"{path}{sep}page%5Bnumber%5D={page}", cookie=cookie)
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


def preset_name_problems(configs, preset_id):
    """Problems with the rename of the built-in preset after the upgrade.

    ``configs`` maps config ids to their API resources. The preset seeded
    before the upgrade must keep its id and carry the new name, and no
    config may still carry the old name.
    """
    problems = []
    if preset_id not in configs:
        problems.append(f"built-in preset {preset_id} is gone")
    else:
        name = configs[preset_id]["attributes"]["name"]
        if name != RENAMED_PRESET_NAME:
            problems.append(
                f"built-in preset {preset_id} is named {name!r}, want {RENAMED_PRESET_NAME!r}"
            )
    old = [cid for cid, c in configs.items() if c["attributes"]["name"] == PRESET_NAME]
    if old:
        problems.append(f"configs {old} still have the name {PRESET_NAME!r}")
    return problems


def expected_preset_theme(listed):
    """The theme an active built-in preset should have after the upgrade.

    The candidate rewrites its built-in presets from its own preset files on
    start, and those name gallery, so a preset ends on gallery whether or
    not the old theme is still listed. Gallery must itself be listed.
    """
    if DEFAULT_THEME not in listed:
        return None, f"{DEFAULT_THEME!r} is not listed by the new image"
    return (
        DEFAULT_THEME,
        f"a built-in preset follows the new image's preset files, so it must be {DEFAULT_THEME!r}",
    )


def config_problems(seeded, got, listed_themes):
    """Differences between the seeded config values and the upgraded ones.

    Only the seeded keys are compared (CUSTOM_CONFIG, plus the theme when
    one was seeded), so a field the candidate adds or fills in on its own
    does not count. CONFIG_EXCEPTIONS lists values retired on purpose.
    Returns (problems, notes) where notes say how the theme was judged.
    """
    problems, notes = [], []
    for key, value in CUSTOM_CONFIG.items():
        want = next(
            (new for k, old, new in CONFIG_EXCEPTIONS if k == key and old == value),
            value,
        )
        if got.get(key) != want:
            problems.append(f"config {key} is {got.get(key)!r}, want {want!r}")
    if "theme" in seeded:
        want_theme, reason = expected_theme(seeded["theme"], listed_themes)
        notes.append(f"theme check: {reason}")
        if got.get("theme") != want_theme:
            problems.append(
                f"config theme is {got.get('theme')!r}, want {want_theme!r}"
            )
    return problems, notes


def settings_problems(want, got):
    """Seeded plugin settings that changed; keys the candidate adds are fine."""
    return [
        f"weather setting {key} is {got.get(key)!r}, want {value!r}"
        for key, value in want.items()
        if got.get(key) != value
    ]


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
            lines = record.splitlines()
            checked = lines
            for first, last in ALLOWED_RECORDS:
                if first.search(lines[0]):
                    ends = [i for i, line in enumerate(lines) if last.search(line)]
                    if ends:
                        allowed.append(lines[0])
                        checked = lines[ends[-1] + 1 :]
                    break
            for word in BAD_LOG_WORDS:
                counts[word] += sum(line.count(word) for line in checked)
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
    def __init__(
        self,
        start,
        candidate,
        split,
        prefix,
        timeout,
        active_preset=False,
        from_image=None,
    ):
        # A start image given by name is a frame run: it stands for a build
        # no release holds, and it seeds frames the releases cannot hold.
        self.local_start = from_image is not None
        self.start = "the start image" if self.local_start else start
        # The built-in preset is called "smplFrm Default" in the releases and
        # "smplFrm" in a newer build.
        self.preset_name = RENAMED_PRESET_NAME if self.local_start else PRESET_NAME
        self.active_preset = active_preset
        self.old_image = from_image or START_IMAGES[start]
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
            "--add-host",
            f"{WEATHER_HOST}:127.0.0.1",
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
        # Pulled here, with retries, so `docker run` never pulls and the
        # pull time is not counted as start-up.
        if self.local_start:
            # Built on this machine; there is nothing to pull.
            if not docker("image", "inspect", "--format", "{{.Id}}", self.old_image):
                raise UpgradeFailed(f"image {self.old_image} not found")
        else:
            pull(self.old_image)
        pull(REDIS_IMAGE)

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
        attrs = dict(CUSTOM_CONFIG, is_active=not self.active_preset)
        presets = api.all("/api/v1/configs")
        has_theme = "theme" in presets[0]["attributes"]
        if has_theme:
            # A newer build has already retired the theme the releases seed.
            attrs["theme"] = DEFAULT_THEME if self.local_start else SEEDED_THEME
        document = {"data": {"type": "configs", "attributes": attrs}}
        if self.local_start:
            # A build newer than the releases keeps the filter on the config,
            # and a new config must say that it has none.
            attrs["library_filter_enabled"] = False
            document["data"]["relationships"] = {"library_filter": {"data": None}}
        config = api.ok("POST", "/api/v1/configs", document)["data"]
        self.seeded["config"] = config
        # The built-in preset's id, to check its rename after the upgrade.
        self.seeded["preset_id"] = next(
            c["id"] for c in presets if c["attributes"]["name"] == self.preset_name
        )
        log(f"seeded config {config['id']} {config['attributes']['name']}")
        if self.active_preset:
            self.activate_preset(api, presets)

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

        self.seeded["all_images"] = self.image_names(api)
        if api.call("GET", "/api/v1/library_filters")[0] == 200:
            self.seed_filter(api)

        self.seeded["images"] = self.image_names(api)
        if self.local_start:
            self.seed_frames(api)
        self.seeded["task_ids"] = {t["id"] for t in api.all("/api/v1/tasks")}
        log(
            f"{self.start} lists {len(self.seeded['images'])} photos: {', '.join(self.seeded['images'])}"
        )

    def activate_preset(self, api, configs):
        """Make the built-in preset the active config.

        Old releases allow a PUT on a preset only when every value is the
        same, so the preset's own values are sent back with is_active=true.
        """
        preset = next(c for c in configs if c["attributes"]["name"] == self.preset_name)
        attrs = dict(preset["attributes"], is_active=True)
        api.ok(
            "PUT",
            f"/api/v1/configs/{preset['id']}",
            {"data": {"type": "configs", "id": preset["id"], "attributes": attrs}},
        )
        self.seeded["preset"] = preset["id"]
        log(
            f"made preset {self.preset_name} ({preset['id']}) active, "
            f"theme {preset['attributes'].get('theme')!r}"
        )

    @staticmethod
    def image_names(api, cookie=None):
        return sorted(
            i["attributes"]["file_name"]
            for i in api.all("/api/v1/images", cookie=cookie)
        )

    def seed_frames(self, api):
        """Two frames, each from its own page load with no cookie.

        The old install lets a frame of any state read photos, so each frame
        is shown reading the seeded list before the upgrade.
        """
        cookies = []
        for _ in range(2):
            value = api.page_cookies().get(FRAME_COOKIE)
            if not value:
                raise UpgradeFailed(
                    f"{self.start}: a page load with no cookie set no {FRAME_COOKIE}"
                )
            cookies.append(f"{FRAME_COOKIE}={value}")
        if cookies[0] == cookies[1]:
            raise UpgradeFailed(f"{self.start}: two page loads made one frame")
        for number, cookie in enumerate(cookies, 1):
            problems = photo_list_problems(
                f"frame {number} before the upgrade",
                self.image_names(api, cookie),
                self.seeded["images"],
            )
            if problems:
                raise UpgradeFailed("; ".join(problems))
        self.seeded["frame_cookies"] = cookies
        log(
            f"seeded {len(cookies)} frames that read {len(self.seeded['images'])} photos"
        )

    def filter_settings(self, api):
        return api.all("/api/v1/library_filter_settings")[0]

    def set_filtering(self, api, enabled):
        settings = self.filter_settings(api)
        api.ok(
            "PUT",
            f"/api/v1/library_filter_settings/{settings['id']}",
            {
                "data": {
                    "type": "library_filter_settings",
                    "id": settings["id"],
                    "attributes": {"enabled": enabled},
                }
            },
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
        self.set_filtering(api, True)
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

        last_failed = []

        def ready():
            status, doc = api.call("GET", "/ready", timeout=5)
            if status == 200:
                return doc
            # Log each change in what /ready says is not ready yet, so a
            # slow start shows which check held it up.
            failed = doc.get("failed") if isinstance(doc, dict) else doc
            if not last_failed or failed != last_failed[-1]:
                last_failed.append(failed)
                log(f"/ready answered {status}, not ready: {failed}")
            return None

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

        configs = {c["id"]: c for c in api.all("/api/v1/configs")}
        active = [cid for cid, c in configs.items() if c["attributes"]["is_active"]]
        want = self.seeded["config"]
        want_active = self.seeded.get("preset", want["id"])
        listed = {t["id"] for t in api.all("/api/v1/themes")}
        if active != [want_active]:
            problems.append(f"active config is {active}, want {want_active}")
        if want["id"] not in configs:
            problems.append(f"seeded config {want['id']} is gone")
        else:
            found, notes = config_problems(
                want["attributes"], configs[want["id"]]["attributes"], listed
            )
            problems += found
            for note in notes:
                log(note)
        problems += preset_name_problems(configs, self.seeded["preset_id"])
        if "preset" in self.seeded and self.seeded["preset"] in configs:
            want_theme, reason = expected_preset_theme(listed)
            log(f"preset theme check: {reason}")
            got_theme = configs[self.seeded["preset"]]["attributes"].get("theme")
            if want_theme is None or got_theme != want_theme:
                problems.append(f"active preset theme is {got_theme!r}: {reason}")

        weather = api.ok("GET", f"/api/v1/plugins/{self.seeded['weather_id']}")["data"]
        problems += settings_problems(
            WEATHER_SETTINGS, weather["attributes"]["settings"]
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
            if not self.filter_settings(api)["attributes"]["enabled"]:
                problems.append("library filtering is off, want on")
            # Releases where the config links its filter must link the seeded
            # filter from the active config.
            link = (
                configs.get(want_active, {})
                .get("relationships", {})
                .get("library_filter")
            )
            if link is not None and (link["data"] or {}).get("id") != flt["id"]:
                problems.append(
                    f"active config links filter {link['data']}, want {flt['id']}"
                )

        images = self.image_names(api)
        if images != self.seeded["images"]:
            problems.append(
                f"GET /api/v1/images lists {images}, want {self.seeded['images']}"
            )
        if "filter" in self.seeded:
            # The filtered list proves the filter still applies. With it off,
            # every photo must still be there.
            self.set_filtering(api, False)
            all_images = self.image_names(api)
            self.set_filtering(api, True)
            if all_images != self.seeded["all_images"]:
                problems.append(
                    f"with filtering off GET /api/v1/images lists {all_images}, "
                    f"want {self.seeded['all_images']}"
                )

        if self.local_start:
            problems += self.frame_problems(api)

        for path in ("/health", "/ready"):
            status, doc = api.call("GET", path, timeout=5)
            if status != 200:
                problems.append(f"{path} answered {status}: {doc}")

        # The image HEALTHCHECK (on the web container only) calls /ready.
        web = self.new[0]

        def healthy():
            status = docker("inspect", "--format", "{{.State.Health.Status}}", web)
            return status if status in ("healthy", "unhealthy") else None

        try:
            health = wait_for(f"Docker health of {web}", healthy, self.timeout)
        except UpgradeFailed as e:
            health = str(e)
        if health != "healthy":
            problems.append(f"Docker health of {web} is {health}")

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

    def frame_problems(self, api):
        """Each seeded frame still reads the same photos, and is active.

        The upgrade approves every frame that was waiting, so none may be
        answered with a 401 for a frame that is not paired yet.
        """
        problems = []
        for number, cookie in enumerate(self.seeded["frame_cookies"], 1):
            label = f"frame {number} after the upgrade"
            try:
                names = self.image_names(api, cookie)
            except UpgradeFailed as e:
                problems.append(f"{label} cannot read photos: {e}")
                continue
            problems += photo_list_problems(label, names, self.seeded["images"])
        for frame in api.all("/api/v1/frames"):
            state_id = frame["relationships"]["state"]["data"]["id"]
            state = api.ok("GET", f"/api/v1/frame_states/{state_id}")["data"]
            if state["attributes"]["state"] != "active":
                problems.append(
                    f"frame {frame['id']} is {state['attributes']['state']}, want active"
                )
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
        if self.active_preset:
            mode += ", preset active"
        log(f"PASS {self.start} -> candidate ({mode}) in {total}s ({timings})")
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    origin = parser.add_mutually_exclusive_group(required=True)
    origin.add_argument(
        "--from",
        dest="start",
        choices=sorted(START_IMAGES),
        help="release to upgrade from",
    )
    origin.add_argument(
        "--from-image",
        dest="from_image",
        help="a start image on this machine, for a build no release holds; "
        "seeds two frames and checks they still read photos",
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
        "--active-preset",
        action="store_true",
        help="save the custom config but make the built-in preset active",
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

    mode = ("split" if args.split else "aio") + (
        "-preset" if args.active_preset else ""
    )
    label = "frames" if args.from_image else args.start.replace(".", "-")
    prefix = args.name or f"smplfrm-upgrade-{label}-{mode}"
    test = UpgradeTest(
        args.start,
        args.candidate,
        args.split,
        prefix,
        args.timeout,
        active_preset=args.active_preset,
        from_image=args.from_image,
    )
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
