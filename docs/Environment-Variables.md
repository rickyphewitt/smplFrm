# Environment Variables

Environment variables seed the initial configuration on first startup. After that, most settings can be managed through the [Settings](Settings) modal.

## Application

| Name | Default | Description |
|------|---------|-------------|
| `SMPL_FRM_LIBRARY_DIRS` | `<settings.py-dir>/../../library` | Comma-separated list of photo directory paths. Spaces around each path are dropped, and so are blank entries such as one left by a trailing comma. A value with no paths (`""` or `,`) falls back to the default and logs a warning. |
| `SMPL_FRM_IMAGE_FORMATS` | `jpg,jpeg,png` | Comma-separated list of image file extensions to scan. Matching ignores case and spaces, so `jpg` also finds `.JPG`. A leading dot is dropped, so `.jpg` works like `jpg`. A value with no formats (`""` or `,`) falls back to `jpg,jpeg,png` and logs a warning. |
| `SMPL_FRM_IMAGE_REFRESH_INTERVAL` | `30000` | How long to display each image (milliseconds). |
| `SMPL_FRM_IMAGE_TRANSITION_INTERVAL` | `10000` | Transition duration between images (milliseconds). |
| `SMPL_FRM_EXTERNAL_PORT` | `8321` | Set when the external port differs from the server port. |
| `SMPL_FRM_HOST` | `localhost` | The name or IP of the machine running Docker. Every screen must open that same name. See [Choosing SMPL_FRM_HOST](#choosing-smpl_frm_host). |
| `SMPL_FRM_PROTOCOL` | `http://` | Set to `https://` for SSL. The frame cookie is `Secure` when this is `https://`, so use https for every way frames reach smplFrm. The login and CSRF cookies follow the same rule. |
| `SMPL_FRM_DISPLAY_DATE` | `True` | Show photo date overlay. |
| `SMPL_FRM_FORCE_DATE_FROM_PATH` | `True` | Use file path (`YYYY/MM`) for photo date instead of EXIF. |
| `SMPL_FRM_DISPLAY_CLOCK` | `True` | Show current date and time. |
| `SMPL_FRM_DISPLAY_WEATHER` | `True` | Display the weather. |
| `SMPL_FRM_TIMEZONE` | `America/Los_Angeles` | IANA timezone identifier. |
| `SMPL_FRM_LIBRARY_RESCAN_SCHEDULE` | `0 3 * * *` | When to rescan the library, so new photos show up with no restart. A five-field cron expression (minute, hour, day of month, month, day of week) read in `SMPL_FRM_TIMEZONE`; the default is 03:00 every night. The syntax is Celery's: day of week is `0`-`6`, Sunday is `0` (`7` is refused), names such as `mon` and steps such as `*/2` work, and shortcuts such as `@daily` are refused. Empty (`""`) turns the nightly rescan off. Read on every start and not stored in the settings, so a change takes effect when the services restart. The Timezone control in the Settings modal does not change it. An invalid expression, or an unknown `SMPL_FRM_TIMEZONE` while a schedule is set, stops startup with an error that names the variable. A run is skipped, and logged, while another scan is running. See [Tasks](Settings#tasks). |
| `SMPL_FRM_IMAGE_CACHE_TIMEOUT` | `300` | Seconds until a cached image is evicted. |
| `SMPL_FRM_IMAGE_FILL_MODE` | `blur` | Aspect ratio fill: `blur`, `border`, or `zoom_to_fill`. |
| `SMPL_FRM_IMAGE_ZOOM_EFFECT` | `True` | Enable slow zoom animation on images. |
| `SMPL_FRM_IMAGE_TRANSITION_TYPE` | `random` | Transition effect: `fade`, `slide-left`, `slide-right`, `zoom`, `none`, or `random`. |
| `SMPL_FRM_THEME` | `gallery` | Visual theme id (`gallery`), applied on first config creation only. Must match a registered theme id (see [Settings](Settings#display)); an unknown value falls back to the default theme and logs a warning rather than failing startup. |

### Choosing SMPL_FRM_HOST

smplFrm only answers to `localhost` and the name in `SMPL_FRM_HOST`. Set it to the name or IP of the machine running Docker, and open that same name on every screen.

For example, if the machine running Docker has the IP `192.168.1.20`:

```
SMPL_FRM_HOST = 192.168.1.20
```

Then open `http://192.168.1.20:8321` on every screen. A screen that opens a different name or IP gets a 400 page that names `SMPL_FRM_HOST`, and the log shows a WARNING line with the name it used.

Login and the other session writes check the address the browser shows against `SMPL_FRM_PROTOCOL`, `SMPL_FRM_HOST` and `SMPL_FRM_EXTERNAL_PORT`. Only that configured address works. The host is compared in lower case, and the port is left out when it is the default for the scheme (80 for `http://`, 443 for `https://`). A page opened at any other address, such as `http://localhost:8321` on the Docker host while `SMPL_FRM_HOST` is an IP, is answered with `403 csrf_failed` and the text "This address does not match the server's address setting. Open the address you set up." To log in on the Docker host itself, set `SMPL_FRM_HOST` to `localhost` or open the configured address there.

The Spotify redirect URI also uses `SMPL_FRM_HOST` (see [Spotify](#spotify)), so update the redirect URI in your Spotify app when you change this value.

## Infrastructure

| Name | Default | Description |
|------|---------|-------------|
| `DJANGO_SECRET_KEY` | made on first start | Django secret key used for cryptographic signing. While it is unset, empty or `change-me`, smplFrm makes a random key on its first start and keeps it in the file `secret_key` in the database folder (`db/secret_key`, the `smplfrm-db` volume in Docker). The web, worker and beat processes read the same file, and it is kept when the container is replaced. Backing that file up is optional: a restore without it makes a new key, which only ends login sessions and a half-done Spotify sign-in. Set this variable only to use a key of your own. |
| `REDIS_HOST` | `localhost` | Hostname of the Redis service. In Docker, set to the compose service name (e.g. `cache`). |
| `REDIS_PASSWORD` | `change-me` | Password for Redis authentication. **Change this in production.** |
| `PYTHONUNBUFFERED` | — | Set to `1` for real-time log output. Recommended for Docker. |
| `SMPL_FRM_STOP_TIMEOUT` | `8` | Docker only. Seconds the container waits for Gunicorn and Celery to stop after `SIGTERM` before it sends `SIGKILL`. A whole number of seconds, at least `1`; `0`, a negative or a non-integer value falls back to `8` and logs a warning. In the shipped compose setup it is set in `docker/compose/config.env`. Keep it below Docker's stop timeout (10 seconds by default). Used only when one container runs all three (no role). See [Docker](Docker#one-container). |

### Generating a secret key

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

## Security

| Name | Default | Description |
|------|---------|-------------|
| `SMPL_FRM_THROTTLE_ANON_RATE` | `500/minute` | Global rate limit for anonymous API requests |
| `SMPL_FRM_THROTTLE_USER_RATE` | `120/minute` | Global rate limit for authenticated API requests |
| `SMPL_FRM_THROTTLE_TASK_RATE` | `10/minute` | Global rate limit for task creation endpoint |

Format: `{number}/{period}` where period is `second`, `minute`, `hour`, or `day`.

### Behavior notes

- **Global bucket**: Rate limiting uses a single shared counter across all clients (not per-IP). All anonymous requests share one bucket, all authenticated requests share another, and all task creation requests share a third.
- **HTTP 429 + Retry-After**: When a limit is exceeded, the API returns HTTP 429 (Too Many Requests) with a `Retry-After` header indicating the number of seconds to wait before retrying.
- **Fail-open**: If Redis is unavailable, the throttle system allows requests through rather than blocking all traffic.
- **Invalid value fallback**: If an environment variable contains an invalid format, the system falls back to the default rate and logs a warning. Check application logs for configuration warnings at startup.
- **UI resilience**: When the frame UI receives a 429 response, it automatically retries with backoff (up to 3 attempts) and displays a subtle informational toast. The current image, Spotify data, and task progress remain visible during rate limiting. If the toast appears frequently, increase `SMPL_FRM_THROTTLE_ANON_RATE`.

## Plugins

Plugin env vars use the prefix `SMPL_FRM_PLUGINS_{PLUGIN_NAME}_`. These override plugin DB settings on every startup.

### Spotify

| Name | Default | Description |
|------|---------|-------------|
| `SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID` | — | Spotify API client ID. See [Spotipy docs](https://spotipy.readthedocs.io/en/latest/#getting-started). |
| `SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_SECRET` | — | Spotify API client secret. Redirect URI must match `{SMPL_FRM_PROTOCOL}{SMPL_FRM_HOST}:{SMPL_FRM_EXTERNAL_PORT}/api/v1/plugins/spotify/callback`. |

### Weather

| Name | Default | Description |
|------|---------|-------------|
| `SMPL_FRM_PLUGINS_WEATHER_COORDS` | `63.1786,-147.4661` | Lat,Long for weather location. [Weather data by Open-Meteo.com](https://open-meteo.com) |
| `SMPL_FRM_PLUGINS_WEATHER_TEMP_UNIT` | `F` | `F` for Fahrenheit, `C` for Celsius. |
| `SMPL_FRM_PLUGINS_WEATHER_PRECIP_UNIT` | `in` | `in` for inches, `mm` for millimeters. |
| `SMPL_FRM_PLUGINS_WEATHER_WINDSPEED_UNIT` | `mph` | `kmh`, `kn`, `ms`, or `mph`. |
