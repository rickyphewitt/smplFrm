# API Standard

smplFrm exposes a REST API under `/api/v1/` following **JSON:API 1.1 with a documented PUT deviation**.

**NOTE: These API standards are for internal API's used by the smplFrm frontend and not intended for external api client use. Breaking changes will occur without warning.**

Planned (design, not built yet): every route except the [anonymous list](#anonymous-routes) will need a login session, or an approved frame for the routes a frame page reads. See [Authentication](#authentication).


## Profile Summary

- **Specification basis:** [JSON:API 1.1](https://jsonapi.org/format/1.1/)
- **Deviation:** Updates use complete-representation `PUT` instead of JSON:API `PATCH`. This is a deliberate design choice — partial updates are not supported.
- **Media type:** `application/vnd.api+json` for all JSON endpoint requests and responses
- **Base path:** `/api/v1/` (preserved across the migration)

## Resource Identity

Every persisted resource uses its existing 16-character alphanumeric `external_id` as the JSON:API `id` field, serialized as a string. Singleton resources (e.g., current weather, current playback state) use an approved stable string identifier.

## Document Structure

### Successful Responses

```json
{
  "data": {
    "type": "images",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "name": "sunset.jpg",
      "view_count": 3
    },
    "relationships": {
      "image": {
        "data": { "type": "images", "id": "aBcDeFgHiJkLmNoP" }
      }
    }
  }
}
```

### Collections (Paginated)

```json
{
  "data": [...],
  "links": {
    "first": "/api/v1/images?page[number]=1",
    "last": "/api/v1/images?page[number]=4",
    "next": "/api/v1/images?page[number]=2",
    "prev": null
  },
  "meta": {
    "pagination": {
      "page": 1,
      "pages": 4,
      "count": 20
    }
  }
}
```

### Error Responses

```json
{
  "errors": [
    {
      "status": "400",
      "code": "invalid_query_parameter",
      "detail": "The query parameter 'sort' is not supported.",
      "source": { "parameter": "sort" }
    }
  ]
}
```

## Complete PUT Updates

All mutable resources require a **complete resource representation** via `PUT`. The request body must include all writable attributes. `PATCH` is not implemented and returns `405 Method Not Allowed`.

```http
PUT /api/v1/configs/aBcDeFgHiJkLmNoP
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "configs",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "name": "My Config",
      "description": "Custom settings",
      "display_date": true,
      "display_clock": true,
      "library_filter_enabled": false,
      ...
    },
    "relationships": {
      "library_filter": { "data": null }
    }
  }
}
```

Writable relationships are part of the complete representation too: a config `PUT` or `POST` without `library_filter_enabled` or `library_filter` is refused (see [Config library filter](#config-library-filter)).

## Media Negotiation

- JSON endpoints require `Accept: application/vnd.api+json` (or compatible)
- Request bodies must use `Content-Type: application/vnd.api+json`
- Exempt endpoints (binary, OAuth) use their native media types

## Authentication

> **Design, not built yet.** This section describes the planned access rules. Today no route needs a login: every route answers as the rest of this document says. Cookies, headers, error codes and limits marked "new" below do not exist yet. This banner is removed when the feature ships.

Once this is built, every route has one scope. A route needs a login session, or an approved frame for the routes a frame page reads, unless it is on the [anonymous list](#anonymous-routes). A route that declares no scope needs the `admin` role, so a forgotten route is closed, not open.

### Scopes

| Scope | Who passes | How |
|-------|------------|-----|
| `anonymous` | Anyone | Nothing. The list is short and fixed (see [Anonymous routes](#anonymous-routes)). |
| `display` | An active frame, or a session whose user has the `admin` role | Cookie `smplfrm_frame` names an active frame. A session with the `admin` role also passes when the request has no frame cookie that names a live frame, so the settings window and scripts can read display data. Reads cover the caller's own frame, config and filter only. |
| `user` | Any logged-in user | Cookie `smplfrm_session`. Own records only: the caller's own sessions, password and user record. Another id answers `403`. |
| `admin` | A logged-in user who has the `admin` role | The same session cookie. The role is read at every request. |

`admin` is the only role for now. More roles can be added later.

The username is an email address, at most 150 characters, stored in lower case so login ignores case. The first account is created by `POST /api/v1/users` under the setup grant (see [Setup (first run)](#setup-first-run)). It gets the `admin` role at once and sets its password at the next setup step.

### Anonymous routes

| Route | Notes |
|-------|-------|
| `GET /` | The frame page. Always `200`, never `401`. It sets the `smplfrm_csrf` cookie, and for a browser without a frame cookie it registers a pending frame. |
| Static files | Unchanged. |
| `GET /health`, `GET /ready` | Unchanged. See [Health checks](Docker#health-checks). |
| `POST /api/v1/login` | Starts a session. `POST` only; there is no `GET` on this URL. |
| `POST /api/v1/setups` | Setup step 1: trades the setup code for a setup grant. It needs only the code. It works only while no admin exists and answers `403` `forbidden` after that. |
| `POST /api/v1/users` | Setup step 2. Not anonymous: it needs the setup grant. Every other caller gets `403` `forbidden`. |
| `PUT /api/v1/passwords/{id}` | Setup step 3, under the setup grant, for the user the grant created. Not anonymous: with neither a session nor a grant it answers `401`. |

Setup takes four calls: the setup code (`POST /api/v1/setups`), the email address (`POST /api/v1/users`), the password (`PUT /api/v1/passwords/{id}`) and then login. The setup code is printed once in the server log and proves access to the server. Setup creates no session. Login starts a session for an existing account. All of them are documented with the resources, setup under [Setup (first run)](#setup-first-run).

Closed setup answers `403` `forbidden`, not `404` and not `401`. This is a stated exception to the rule that a call with no session gets `401`: setup is anonymous only while no admin exists.

### Cookies

Four cookies. All use `SameSite=Lax` and `Path=/`. `Secure` is set only when `SMPL_FRM_PROTOCOL=https://`. It follows that setting, not the request.

| Cookie | Today | Set by | Lifetime | `HttpOnly` | Purpose |
|--------|-------|--------|----------|------------|---------|
| `smplfrm_frame` | Exists. The lifetime changes. | `GET /`. Set again on any response when the cookie is older than 1 day. | 400 days (`Max-Age=34560000`). Today the cookie is set for 10 years. | Yes | The frame credential: a 43-character random token. The server keeps only its SHA-256 hash. |
| `smplfrm_session` | New | Login only. Setup makes no session. | 7 days idle (`Max-Age=604800`). Set again at most once a day while the session is used. | Yes | The login session: a 43-character random token. The server keeps only its SHA-256 hash. |
| `smplfrm_csrf` | New | `GET /`, every `401` of a protected route, and login. Setup does not change it. | One year (Django's default `CSRF_COOKIE_AGE`) | No, the page script reads it | The CSRF secret. It is not a login credential. |
| `smplfrm_setup` | New | `POST /api/v1/setups` | 30 minutes (`Max-Age=1800`), fixed, never extended. Cleared when the password step of setup succeeds. | Yes | The setup grant: a 43-character random token. The server keeps only its SHA-256 hash. It is not a session. It opens only `POST /api/v1/users` and `PUT /api/v1/passwords/{id}` for its own user, while no admin exists. |

- `smplfrm_session` is cleared by logout, by deleting the caller's own session, and by any `401` that finds the cookie unknown or expired.
- On plain http (`SMPL_FRM_PROTOCOL=http://`) login works, and the cookies cross the network in clear text. On https, a visit by plain http gets no cookies, because browsers drop `Secure` cookies on http.
- The names differ from Django's `sessionid` and `csrftoken` on purpose. Cookies are not separated by port, so another app on the same host would overwrite them.
- Spotify authorization also uses Django's `sessionid` cookie for its OAuth `state`. That cookie is not a login.

### CSRF token and Origin

| Header | When | If missing or wrong |
|--------|------|---------------------|
| `X-CSRFToken: <value of the smplfrm_csrf cookie>` | Every `POST`, `PUT`, `PATCH` and `DELETE` sent with `smplfrm_session`, and login and the three setup writes. Never on `GET`, `HEAD` or `OPTIONS`. | `403` `csrf_failed` |
| `Origin` | Browsers send it on writes. Scripts need not add it. | When present on any `POST`, `PUT`, `PATCH` or `DELETE`, it must match `SMPL_FRM_PROTOCOL` + `SMPL_FRM_HOST` + `SMPL_FRM_EXTERNAL_PORT`, or the answer is `403` `csrf_failed`. Absent: allowed. |

- The token is the value of the `smplfrm_csrf` cookie, copied into the header. The value changes at login, so read the cookie again after it. Setup does not change it.
- A write sent with only the frame cookie (the image preload task) needs no token. That cookie is `SameSite=Lax` and the JSON media type forces a preflight. It still gets the `Origin` check, so a wrong proxy setting also stops the frame's preload.
- A script gets its first `smplfrm_csrf` cookie from the `401` of its first call.
- The three setup writes (`POST /api/v1/setups`, `POST /api/v1/users`, `PUT /api/v1/passwords/{id}` under the grant) check the CSRF token and the `Origin` as any write does. `POST /api/v1/setups` and `POST /api/v1/users` then check the setup state or the grant, and answer `403` `forbidden`, never `401`.
- Order of checks on a write: media type, query, authentication (`401`), CSRF (`403`), scope (`403`), throttle (`429`), body (`400`). A caller with no session gets `401` before the CSRF check, so a script learns "log in" first.

### Who gets which answer

Each cell is a status and a code. A frame row means a frame cookie that names a live frame and no session. `display` routes and the state of the caller's own frame are the routes a frame page reads.

| Caller | `anonymous` routes | `user` routes | `admin` routes | `display` routes | State of the caller's own frame (`frame_states`) |
|--------|--------------------|---------------|----------------|------------------|--------------------------------------------------|
| No cookie | `200` | `401` `authentication_required` | `401` `authentication_required` | `401` `frame_not_registered` | `401` `frame_not_registered` |
| Frame cookie that names no live frame | `200` | `401` `authentication_required` | `401` `authentication_required` | `401` `frame_not_registered` | `401` `frame_not_registered` |
| `active` frame | `200` | `401` `authentication_required` | `403` `forbidden` | `200` | `200` |
| `pending` frame | `200` | `401` `authentication_required` | `403` `forbidden` | `401` `frame_not_paired` | `200` |
| `blocked` frame | `200` | `401` `authentication_required` | `403` `forbidden` | `401` `frame_blocked` | `200` |
| Session, no `admin` role | `200` | `200`, own records. Another id: `403` `forbidden` | `403` `forbidden` | A live frame cookie decides (see below). Otherwise `401` `frame_not_registered` | `200` for its own live frame in any state. Otherwise `401` `frame_not_registered` |
| Setup grant holder, no admin exists yet | `200` | `401` `setup_required`, except `PUT /api/v1/passwords/{id}` for the grant's own user: `200` | `401` `setup_required`, except `POST /api/v1/users`: `201` | Decided by its frame cookie, as in the rows above | Decided by its frame cookie, as in the rows above |
| Session with the `admin` role | `200` | `200`, own records | `200` | A live frame cookie decides (see below). Otherwise `200` | `200`, any frame |

- **Before the first admin exists.** While no admin exists (no user has the `admin` role together with a usable password), the `user` and `admin` columns answer `401` `setup_required` instead of `401` `authentication_required`. A frame cookie of any kind on an `admin` route also answers `401` `setup_required`, not `403`. The `403` for a frame on an `admin` route applies only once an admin exists. The `display` column does not change, so active frames keep working. The page uses the code to show the setup steps instead of the login form.
- **A session and a frame cookie together.** On `display` routes, a cookie that names a live frame decides by that frame's state, even when the request also carries a session: `active` gives `200`, `pending` gives `401` `frame_not_paired`, `blocked` gives `401` `frame_blocked`. A block therefore stops a frame at once, also in a browser where an admin is logged in. With no cookie for a live frame, the role decides, as in the table. On `user` and `admin` routes the session decides.
- **When the check cannot run.** If the server cannot check who the caller is (a database or cache error), every protected route answers `503` `service_unavailable` instead of any cell above. This comes before any `401` or `403`.
- **Setup grant.** The `smplfrm_setup` cookie is not a session. It opens only `POST /api/v1/users` and `PUT /api/v1/passwords/{id}` for its own user, while no admin exists. `POST /api/v1/users` answers `403` `forbidden` to every other caller: no credential, a frame cookie, a session, or an admin session.
- **One `403` for three cases.** No scope, another record's id and an unknown id all answer the same `403` `forbidden` document, detail `Access denied`. The scope check runs before the lookup, so a caller cannot learn which ids exist.
- **Block and removal.** A block or removal of a frame takes effect on its next request.
- **Image bytes.** `GET /api/v1/images/{id}/display` gives the same statuses, but its `401` has an empty body (see [Protocol Exemptions](#protocol-exemptions)).
- **User records.** The `admin` role may also read any user record. The users list is an `admin` route.

### Headers on 401 and 403

- Every `401` of a protected route carries `WWW-Authenticate: Session realm="smplfrm"` and `Cache-Control: no-store`, and sets the `smplfrm_csrf` cookie. This holds for the JSON answers, the frame codes, the empty image `401` and the HTML page of the Spotify callback. An existing cookie value is reused, so repeating the call is safe. `Session` is not a scheme browsers know, so they show no password box.
- The `401` `invalid_credentials` of a wrong login is not on a protected route. It has no `WWW-Authenticate` header.
- A `403` carries no extra header and does not set `smplfrm_csrf`. Its caller already holds the cookie from the page load or the login.

### Shared answers

Every protected route can give these. The bodies are in [Error Handling](#authentication-and-access-errors).

| Status | Code | When |
|--------|------|------|
| `401` | `authentication_required` | A `user` route with no valid session, whatever frame cookie is present. An `admin` route with no session and no frame cookie that names a live frame. A session cookie that is unknown or expired. |
| `401` | `setup_required` | A `user` or `admin` route with no valid session while no admin exists (no user has the `admin` role together with a usable password). |
| `401` | `frame_not_registered`, `frame_not_paired`, `frame_blocked` | A `display` route, or the state of the caller's own frame, as in the table above. |
| `403` | `forbidden` | Valid credentials with too little scope, another record's id, or an unknown id. Also: setup when an admin already exists, and `POST /api/v1/users` without a valid setup grant. |
| `403` | `csrf_failed` | A missing or wrong `X-CSRFToken`, or a wrong `Origin`. |
| `429` | `rate_limited` | A limit in the next section. `Retry-After` gives the wait. |
| `503` | `service_unavailable` | The login counters cannot be read, or the credential check cannot run. The request is refused, never let through. |

### Rate limits

| Limit | Applies to | Rate | Today |
|-------|-----------|------|-------|
| Callers with no session | Every caller with no session, frames included. One shared bucket. | `SMPL_FRM_THROTTLE_ANON_RATE`, default 500/minute | Exists |
| Callers with a session | Every caller with a session. One shared bucket. | `SMPL_FRM_THROTTLE_USER_RATE`, default 120/minute | Exists |
| Wrong passwords per username | Login, and a password change with a wrong current password | After 5 wrong passwords in 15 minutes the username is locked for 15 minutes, counted from the 5th failure. The 6th try answers `429`, even with the right password. | New |
| Login, all usernames | Login | 60 per minute | New |
| Wrong setup codes | `POST /api/v1/setups` | After 5 wrong codes in 15 minutes setup is locked for 15 minutes, counted from the 5th failure. One counter for the whole route. The 6th try answers `429`, even with the right code. | New |
| Setup grant calls | `POST /api/v1/users` and `PUT /api/v1/passwords/{id}` under one setup grant | 10 calls per grant, whether they succeed or not. The 11th answers `429`. `Retry-After` is the seconds until the grant ends (30 minutes at most). | New |
| Frame pairing | Approving a frame by its code | `SMPL_FRM_THROTTLE_PAIRING_RATE`, 10/minute | New |
| Task creation | `POST /api/v1/tasks` | `SMPL_FRM_THROTTLE_TASK_RATE`, default 10/minute | Exists |

- A refusal answers `429` with `Retry-After: <whole seconds>`. For a lock, the value is the seconds until the lock ends: 900 right after the lock, then counting down. The body says only `Request was throttled.`. The wait time is in the header only.
- The key of the username lock is the lower-cased email address, so a username that does not exist is counted like a real one.
- The login-type counters (wrong passwords per username, login for all usernames, wrong setup codes) and the setup grant call count fail closed. If the cache or the count cannot be read, the route answers `503`. The other limits fail open, as they do today.
- Login limits do not affect display requests.
- A `401` does not use up a bucket, because permission checks run before limits.
- No `X-RateLimit-*` header is sent.

### Settings window flow

The frame page always answers `200` and sets `smplfrm_csrf`, so the settings window loads on every frame, also one that is not approved yet.

1. The user opens the settings window. If the page holds no session, it calls `GET /api/v1/sessions` as a probe.
2. `200`: the user is logged in and the settings show.
3. `401` `authentication_required`: an admin exists, so the window shows the login form. The page sends `POST /api/v1/login` with `X-CSRFToken`. The `201` sets `smplfrm_session` and a new `smplfrm_csrf`.
4. `401` `setup_required`: no admin exists, so the window shows the setup steps. (a) The setup code from the server log: the page sends `POST /api/v1/setups`, and the `201` sets the `smplfrm_setup` cookie. (b) The email address: `POST /api/v1/users`. An address that is already in use answers `400` `username_invalid` and the user picks another. (c) The password: `PUT /api/v1/passwords/{id}`. The `200` closes setup and approves this browser's frame if it is still pending. No session exists yet. (d) The window shows the login form and the user logs in as in step 3. A reload in the middle of setup goes back to the code step. The grant cookie is `HttpOnly`, so the page cannot tell which step it was on and does not try to resume.
5. `429` or `503`: the window shows the error and offers a retry.
6. A later `401`, or a `403` on an `admin` call, means the session ended. The page goes back to step 1.
7. Log out: `POST /api/v1/logout` answers `204` and the window shows the login form.

A frame needs no login. An unapproved frame loads the page with its pairing card, and its own API calls answer `401` `frame_not_paired` until an admin approves it. The routes in this flow are documented with the resources.

A script calls any protected route first, for example `GET /api/v1/sessions`, and keeps the `smplfrm_csrf` cookie of the `401`. It then sends `POST /api/v1/login` with that cookie and `X-CSRFToken`, and calls any route with the session cookie.

## Strict Query Policy

The API enforces a closed query surface:

- **Supported:** `page[number]`, explicitly approved `filter[field]` parameters per route
- **Rejected with 400:** `include`, `fields[...]`, `sort`, unknown parameters, raw ORM lookups

No client-controlled page size. The server uses `SMPL_FRM_API_PAGE_SIZE` (default: 5).

## Pagination

All resource collections use server-controlled `page[number]` pagination:

- Page size is fixed at `SMPL_FRM_API_PAGE_SIZE` (default: 5, positive integer, environment-configurable)
- Clients cannot override page size
- Response includes `links` (first/last/next/prev) and `meta.pagination` (page/pages/count)

## Relationships

Related resources are expressed as identifier-only linkage objects:

```json
"relationships": {
  "image": {
    "data": { "type": "images", "id": "aBcDeFgHiJkLmNoP" }
  }
}
```

- The `id` in relationships must be the related resource's `external_id` (16-character alphanumeric), never the internal database primary key
- No `included` compound documents (never emitted)
- No inline embedding of related objects
- Related data is never duplicated under `attributes`
- Relationship objects carry `data` only, with no `meta`; count a to-many relationship's `data` yourself

## Error Handling

- All JSON endpoint errors return a top-level `errors` array (never `data`)
- Error objects include: `status` (string), `code` (stable identifier), `detail` (safe message), `source` (where applicable)
- No raw exceptions, filesystem paths, database details, tokens, or secrets in error responses
- Unexpected server errors return a generic `500` with a stable code

### Authentication and access errors

> **Design, not built yet.** The codes below marked "new" do not exist today. `forbidden` and `rate_limited` exist today. The detail of `rate_limited` changes: it no longer names the wait time. Who gets which code is in [Authentication](#authentication).

- Every `401` of a protected route carries `WWW-Authenticate: Session realm="smplfrm"` and `Cache-Control: no-store`, and sets the `smplfrm_csrf` cookie. The `401` `invalid_credentials` of a wrong login is not on a protected route and has none of these.
- A `403` carries no extra header.
- If the server cannot check a credential (a database or cache error), every protected route answers `503` `service_unavailable`, before any `401` or `403`. The weather route keeps its own `503` for a missing or failing weather service.
- All bodies use `Content-Type: application/vnd.api+json`, except the bodyless `401` of the image bytes route (see [Protocol Exemptions](#protocol-exemptions)).

| Status | Code | Detail | Returned by |
|--------|------|--------|-------------|
| `401` | `authentication_required` (new) | `Authentication Required` | A protected route with no valid session |
| `401` | `setup_required` (new) | `No account exists yet. Create the first account with the setup code from the server log.` | A `user` or `admin` route while no admin exists |
| `401` | `frame_not_registered` (new) | `This browser is not registered as a frame. Reload the page.` | A `display` route with no frame cookie, or one that names no live frame |
| `401` | `frame_not_paired` (new) | `This frame is not approved yet. Enter its pairing code in settings.` | A `display` route called by a `pending` frame |
| `401` | `frame_blocked` (new) | `This frame has been blocked.` | A `display` route called by a `blocked` frame |
| `401` | `invalid_credentials` (new) | `The username or password is wrong.` | Login: a wrong username, a wrong password, no such account, a user with no usable password, or a username that is not an email address. One document for all of them |
| `403` | `forbidden` | `Access denied` | Too little scope, another record's id, or an unknown id. Also closed setup, and `POST /api/v1/users` without a valid setup grant |
| `403` | `csrf_failed` (new) | `CSRF check failed. Reload the page and try again.` | A missing or wrong `X-CSRFToken`, or a wrong `Origin` |
| `403` | `setup_code_invalid` (new) | `The setup code is wrong.` | `POST /api/v1/setups`, with a wrong setup code |
| `400` | `username_invalid` (new) | `Enter a valid email address.` | `POST /api/v1/users`, when the username is not an email address or is longer than 150 characters |
| `400` | `username_invalid` (new) | `This email address is already in use.` | `POST /api/v1/users`, when the lower-cased address belongs to another user |
| `400` | `password_invalid` (new) | The message of the failed password rule, one error per rule | The setup password step and a password change, with a password that breaks the rules |
| `400` | `current_password_invalid` (new) | `The current password is wrong.` | Password change, with a wrong current password |
| `400` | `pairing_code_invalid` (new) | `The pairing code is wrong or has expired.` | Frame pairing, with a wrong, malformed, expired or used code |
| `429` | `rate_limited` | `Request was throttled.` | A rate limit. The wait time is in the `Retry-After` header only |
| `503` | `service_unavailable` (new) | `The server cannot check this request right now. Try again later.` | The login counters cannot be read, or the credential check cannot run |

The routes named in the last column are documented with the resources. The setup routes are under [Setup (first run)](#setup-first-run).

Example bodies, one per code:

`authentication_required`

```json
{ "errors": [ { "status": "401", "code": "authentication_required", "detail": "Authentication Required" } ] }
```

`setup_required`

```json
{ "errors": [ { "status": "401", "code": "setup_required", "detail": "No account exists yet. Create the first account with the setup code from the server log." } ] }
```

`frame_not_registered`

```json
{ "errors": [ { "status": "401", "code": "frame_not_registered", "detail": "This browser is not registered as a frame. Reload the page." } ] }
```

`frame_not_paired`

```json
{ "errors": [ { "status": "401", "code": "frame_not_paired", "detail": "This frame is not approved yet. Enter its pairing code in settings." } ] }
```

`frame_blocked`

```json
{ "errors": [ { "status": "401", "code": "frame_blocked", "detail": "This frame has been blocked." } ] }
```

`invalid_credentials`

```json
{ "errors": [ { "status": "401", "code": "invalid_credentials", "detail": "The username or password is wrong." } ] }
```

`forbidden`

```json
{ "errors": [ { "status": "403", "code": "forbidden", "detail": "Access denied" } ] }
```

`csrf_failed`

```json
{ "errors": [ { "status": "403", "code": "csrf_failed", "detail": "CSRF check failed. Reload the page and try again." } ] }
```

`setup_code_invalid`

```json
{ "errors": [ { "status": "403", "code": "setup_code_invalid", "detail": "The setup code is wrong.", "source": { "pointer": "/data/attributes/setup_code" } } ] }
```

`username_invalid`

```json
{ "errors": [ { "status": "400", "code": "username_invalid", "detail": "Enter a valid email address.", "source": { "pointer": "/data/attributes/username" } } ] }
```

`username_invalid` (address already in use)

```json
{ "errors": [ { "status": "400", "code": "username_invalid", "detail": "This email address is already in use.", "source": { "pointer": "/data/attributes/username" } } ] }
```

`password_invalid` (the pointer is `/data/attributes/new_password` on a password change)

```json
{ "errors": [ { "status": "400", "code": "password_invalid", "detail": "This password is too common.", "source": { "pointer": "/data/attributes/password" } } ] }
```

`current_password_invalid`

```json
{ "errors": [ { "status": "400", "code": "current_password_invalid", "detail": "The current password is wrong.", "source": { "pointer": "/data/attributes/current_password" } } ] }
```

`pairing_code_invalid`

```json
{ "errors": [ { "status": "400", "code": "pairing_code_invalid", "detail": "The pairing code is wrong or has expired." } ] }
```

`rate_limited` (with the header `Retry-After: 900` right after a lock)

```json
{ "errors": [ { "status": "429", "code": "rate_limited", "detail": "Request was throttled." } ] }
```

`service_unavailable`

```json
{ "errors": [ { "status": "503", "code": "service_unavailable", "detail": "The server cannot check this request right now. Try again later." } ] }
```

## Protocol Exemptions

The following routes retain their native protocol and bypass JSON:API negotiation:

| Route | Protocol | Reason |
|-------|----------|--------|
| `/api/v1/images/{id}/display` | Binary `image/jpeg` | Frame image delivery with resize parameters |
| `/api/v1/images/{id}/display` (`403`) | Empty body | Anti-enumeration: unknown `external_id` and a missing source file are collapsed into one indistinguishable, bodyless `403` because the route is consumed as an `<img>` source that cannot read a response body. The `400` dimension-validation response on this same route remains JSON:API (`errors` array, `application/vnd.api+json`) and is not exempt. |
| `/api/v1/images/{id}/display` (`401`) | Empty body | Planned, not built yet. A caller with no frame cookie, one whose cookie names no live frame, or a `pending` or `blocked` frame gets a bodyless `401`, because the route is consumed as an `<img>` source that cannot read a response body. The status is the signal. It carries the same headers as every `401` of a protected route (see [Authentication](#authentication)). The bodyless `403` for an unknown id stays. |
| `/api/v1/plugins/spotify/callback` | OAuth2 redirect/HTML | OAuth code/state exchange and error recovery |
| `/api/v1/plugins/spotify/callback` (`401`) | HTML recovery page | Planned, not built yet. A callback with no login session answers `401` with the existing HTML recovery page and the text "Log in to smplFrm, then connect Spotify again." It carries the same headers as every `401` of a protected route. |
| Any `204` response | Empty body | Delete confirmations and similar |
| `/health`, `/ready` | Plain JSON, `200` or `503` | Docker health probes outside `/api/v1`, with no login and no rate limit. See [Health checks](Docker#health-checks). |

## Plugin Author Obligations

Plugins registering API routes under `/api/v1/plugins/{name}/` must either:
1. **Inherit** the shared JSON:API profile (parser, renderer, serializer conventions, strict queries, pagination, errors), or
2. **Declare an explicit exemption** in the route contract manifest with an approved reason and expected protocol

Plugin-specific business logic must remain self-contained behind declared interfaces. Core code must not import plugin internals.

## Filters

Filtering uses equality-only `filter[field]` syntax on approved fields per endpoint:

```
GET /api/v1/images_metadata?filter[image]=aBcDeFgHiJkLmNoP
```

No arbitrary ORM lookups, no legacy filter spellings after migration cutover.

## Custom Actions

Some endpoints expose non-CRUD actions:

| Route | Method | Description |
|-------|--------|-------------|
| `/api/v1/configs/apply` | POST | Apply active preset to new custom config |
| `/api/v1/configs/{id}/activate` | POST | Activate a specific config |
| `/api/v1/images/next` | GET | Select next image for display |

Custom actions return standard JSON:API resource documents.

The Settings screen calls the config marked `is_active` the default config.

## Resources

### Tasks

Background operations (library rescanning, cache clearing, image count reset) are exposed as **polymorphic task resources**. The task type becomes the JSON:API `type` field, enabling type-specific behavior in future versions.

**Endpoint:** `/api/v1/tasks`

**Polymorphic Types:**
| Type | Description |
|------|-------------|
| `rescan_library_tasks` | Rescan photo library directories |
| `clear_cache_tasks` | Clear cached image data |
| `reset_image_count_tasks` | Reset image view counts |

#### Create Task (POST)

```http
POST /api/v1/tasks
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "rescan_library_tasks",
    "attributes": {}
  }
}
```

**Response (201 Created):**
```json
{
  "data": {
    "type": "rescan_library_tasks",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "label": "Rescan Library",
      "status": "pending",
      "progress": 0,
      "error": "",
      "created": "2026-08-05T10:30:00Z"
    }
  }
}
```

**Error Responses:**
- `409 Conflict` — A task of this type is already pending or running
- `409 Conflict` — Invalid task type (type not in accepted list)
- `500 Internal Server Error` — Server error during task creation

#### Get Task (GET)

```http
GET /api/v1/tasks/aBcDeFgHiJkLmNoP
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": {
    "type": "rescan_library_tasks",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "label": "Rescan Library",
      "status": "running",
      "progress": 45,
      "error": "",
      "created": "2026-08-05T10:30:00Z"
    }
  }
}
```

**Error Responses:**
- `403 Forbidden` — Task not found (prevents ID enumeration)

#### List Tasks (GET)

```http
GET /api/v1/tasks?page[number]=1
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": [
    {
      "type": "rescan_library_tasks",
      "id": "aBcDeFgHiJkLmNoP",
      "attributes": {
        "label": "Rescan Library",
        "status": "completed",
        "progress": 100,
        "error": "",
        "created": "2026-08-05T10:30:00Z"
      }
    },
    {
      "type": "clear_cache_tasks",
      "id": "qRsTuVwXyZaBcDeF",
      "attributes": {
        "label": "Clear Cache",
        "status": "failed",
        "progress": 30,
        "error": "Disk write error",
        "created": "2026-08-05T09:15:00Z"
      }
    }
  ],
  "links": {
    "first": "/api/v1/tasks?page[number]=1",
    "last": "/api/v1/tasks?page[number]=2",
    "next": "/api/v1/tasks?page[number]=2",
    "prev": null
  },
  "meta": {
    "pagination": {
      "page": 1,
      "pages": 2,
      "count": 8
    }
  }
}
```

#### Delete Task (DELETE)

```http
DELETE /api/v1/tasks/aBcDeFgHiJkLmNoP
```

**Response:** `204 No Content`

**Error Responses:**
- `403 Forbidden` — Task not found (prevents ID enumeration)

#### Task Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `label` | string | Human-readable task type label for UI display |
| `status` | string | One of: `pending`, `running`, `completed`, `failed` |
| `progress` | integer | Completion percentage (0-100) |
| `error` | string | Error message if status is `failed`, empty otherwise |
| `created` | datetime | ISO 8601 creation timestamp |

#### Notes

- Tasks are **read-only** after creation — `PUT` and `PATCH` return `405 Method Not Allowed`
- Only one task per type can be `pending` or `running` at a time
- Tasks are soft-deleted and retained for history
- Rate limiting: `SMPL_FRM_THROTTLE_TASK_RATE` (default: `10/minute`)



### Images

Image resources represent photos in the library. Images are read-only through the API.

**Endpoint:** `/api/v1/images`

#### List Images (GET)

```http
GET /api/v1/images?page[number]=1
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": [
    {
      "type": "images",
      "id": "aBcDeFgHiJkLmNoP",
      "attributes": {
        "name": "sunset.jpg",
        "file_name": "sunset.jpg",
        "created": "2026-08-05T10:30:00Z",
        "updated": "2026-08-05T10:30:00Z",
        "view_count": 42
      }
    }
  ],
  "links": {
    "first": "/api/v1/images?page[number]=1",
    "last": "/api/v1/images?page[number]=10",
    "next": "/api/v1/images?page[number]=2",
    "prev": null
  },
  "meta": {
    "pagination": {
      "page": 1,
      "pages": 10,
      "count": 50
    }
  }
}
```

#### Get Image (GET)

```http
GET /api/v1/images/aBcDeFgHiJkLmNoP
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": {
    "type": "images",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "name": "sunset.jpg",
      "file_name": "sunset.jpg",
      "created": "2026-08-05T10:30:00Z",
      "updated": "2026-08-05T10:30:00Z",
      "view_count": 42
    }
  }
}
```

**Error Responses:**
- `403 Forbidden` — Image not found (prevents ID enumeration)

#### Next Image (GET)

Select the next image for display cycling and preload upcoming images.

```http
GET /api/v1/images/next?width=1920&height=1080
Accept: application/vnd.api+json
```

**Query Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `width` | integer | 100 | Target display width in pixels |
| `height` | integer | 100 | Target display height in pixels |

**Response (200 OK):**
```json
{
  "data": {
    "type": "images",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "name": "sunset.jpg",
      "file_name": "sunset.jpg",
      "created": "2026-08-05T10:30:00Z",
      "updated": "2026-08-05T10:30:00Z",
      "view_count": 42
    }
  }
}
```

**Error Responses:**
- `400 Bad Request` — Invalid dimension parameters (non-numeric, zero, negative, or exceeds max)
- `404 Not Found` — No images available in library

#### Display Image (GET) — Protocol Exempt

Returns binary image data for display. **Not a JSON:API endpoint.**

```http
GET /api/v1/images/aBcDeFgHiJkLmNoP/display?width=1920&height=1080
```

**Query Parameters:**
| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `width` | integer | 100 | Target width in pixels |
| `height` | integer | 100 | Target height in pixels |

**Response (200 OK):**
- Content-Type: `image/jpeg`
- Body: Binary image data

**Error Responses:**
- `400 Bad Request` — Invalid dimension parameters
- `404 Not Found` — Image file not found on disk

#### Image Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `name` | string | Display name of the image |
| `file_name` | string | Original filename |
| `created` | datetime | ISO 8601 creation timestamp |
| `updated` | datetime | ISO 8601 last update timestamp |
| `view_count` | integer | Number of times image has been displayed |

#### Notes

- Images are **read-only** — `POST`, `PUT`, `PATCH`, `DELETE` return `405 Method Not Allowed`
- `file_path` is intentionally excluded from responses for security
- View count is incremented each time `/display` is called
- The `/next` endpoint triggers background caching of upcoming images
- When [library filtering](#library-filter-settings) is enabled, only images matching the active filter are listed, returned, displayed, cached, or preloaded. Any other image id returns `403`, the same as an unknown id



### Image Metadata

Image metadata resources contain EXIF-derived information about images, primarily the date the photo was taken.

**Endpoint:** `/api/v1/images_metadata`

#### List Image Metadata (GET)

```http
GET /api/v1/images_metadata?page[number]=1
Accept: application/vnd.api+json
```

**Query Parameters:**
| Parameter | Type | Description |
|-----------|------|-------------|
| `page[number]` | integer | Page number (default: 1) |
| `filter[image]` | string | Filter by image external_id |

**Response (200 OK):**
```json
{
  "data": [
    {
      "type": "image_metadata",
      "id": "aBcDeFgHiJkLmNoP",
      "attributes": {
        "taken": "2024-06-15T14:30:00Z",
        "created": "2026-08-05T10:30:00Z",
        "updated": "2026-08-05T10:30:00Z"
      },
      "relationships": {
        "image": {
          "data": { "type": "images", "id": "qRsTuVwXyZaBcDeF" }
        }
      }
    }
  ],
  "links": {
    "first": "/api/v1/images_metadata?page[number]=1",
    "last": "/api/v1/images_metadata?page[number]=5",
    "next": "/api/v1/images_metadata?page[number]=2",
    "prev": null
  },
  "meta": {
    "pagination": {
      "page": 1,
      "pages": 5,
      "count": 25
    }
  }
}
```

#### Filter by Image

```http
GET /api/v1/images_metadata?filter[image]=aBcDeFgHiJkLmNoP
Accept: application/vnd.api+json
```

Returns metadata for the specified image only.

#### Get Image Metadata (GET)

```http
GET /api/v1/images_metadata/aBcDeFgHiJkLmNoP
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": {
    "type": "image_metadata",
    "id": "aBcDeFgHiJkLmNoP",
    "attributes": {
      "taken": "2024-06-15T14:30:00Z",
      "created": "2026-08-05T10:30:00Z",
      "updated": "2026-08-05T10:30:00Z"
    },
    "relationships": {
      "image": {
        "data": { "type": "images", "id": "qRsTuVwXyZaBcDeF" }
      }
    }
  }
}
```

**Error Responses:**
- `403 Forbidden` — Metadata not found (prevents ID enumeration)

#### Image Metadata Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `taken` | datetime or null | ISO 8601 timestamp when the photo was taken, from EXIF or the `YYYY/MM` folder in its path. `null` when no date was found. See [Photo dates](Settings#photo-dates). |
| `created` | datetime | ISO 8601 record creation timestamp |
| `updated` | datetime | ISO 8601 last update timestamp |

#### Relationships

| Relationship | Type | Description |
|--------------|------|-------------|
| `image` | Image | Parent image this metadata belongs to |

#### Notes

- Image metadata is **read-only** — `POST`, `PUT`, `PATCH`, `DELETE` return `405 Method Not Allowed`
- When [library filtering](#library-filter-settings) is enabled, only metadata for images matching the active filter is returned; other ids return `403`



### Weather

Weather provides current weather conditions as a singleton resource. The plugin must be configured with valid coordinates and API credentials.

**Endpoint:** `/api/v1/plugins/weather/current`

#### Get Current Weather (GET)

```http
GET /api/v1/plugins/weather/current
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": {
    "type": "weather",
    "id": "current",
    "attributes": {
      "temperature": "72",
      "temperature_scale": "°F",
      "daily_low": "65",
      "daily_low_scale": "°F",
      "daily_high": "78",
      "daily_high_scale": "°F"
    }
  }
}
```

**Error Responses:**
- `503 Service Unavailable` — Weather service unavailable (plugin not configured or API error)

#### Weather Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `temperature` | string | Current temperature value |
| `temperature_scale` | string | Temperature unit (e.g., "°F", "°C") |
| `daily_low` | string | Today's forecasted low temperature |
| `daily_low_scale` | string | Low temperature unit |
| `daily_high` | string | Today's forecasted high temperature |
| `daily_high_scale` | string | High temperature unit |

#### Notes

- Weather is a **singleton resource** with fixed ID `"current"`
- Weather is **read-only** — `POST`, `PUT`, `PATCH`, `DELETE` return `405 Method Not Allowed`
- No query parameters are accepted



### Spotify Status

Spotify status provides current playback state as a singleton resource with an optional track relationship. OAuth authorization is required before use.

**Endpoint:** `/api/v1/plugins/spotify/status`

#### Get Current Status (GET)

```http
GET /api/v1/plugins/spotify/status
Accept: application/vnd.api+json
```

**Response (200 OK) — Playing:**
```json
{
  "data": {
    "type": "spotify_status",
    "id": "current",
    "attributes": {
      "configured": true,
      "is_playing": true
    },
    "relationships": {
      "track": {
        "data": { "type": "spotify_tracks", "id": "a1b2c3d4e5f67890" }
      }
    }
  },
  "included": [
    {
      "type": "spotify_tracks",
      "id": "a1b2c3d4e5f67890",
      "attributes": {
        "artist": "Artist Name",
        "song": "Song Title"
      }
    }
  ]
}
```

**Response (200 OK) — Not Playing:**
```json
{
  "data": {
    "type": "spotify_status",
    "id": "current",
    "attributes": {
      "configured": true,
      "is_playing": false
    },
    "relationships": {
      "track": {
        "data": null
      }
    }
  }
}
```

**Response (200 OK) — Not Configured:**
```json
{
  "data": {
    "type": "spotify_status",
    "id": "current",
    "attributes": {
      "configured": false,
      "is_playing": false
    }
  }
}
```

**Error Responses:**
- `401 Unauthorized` — Spotify authorization missing or expired
- `500 Internal Server Error` — Failed to retrieve Spotify status

#### Spotify Status Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `configured` | boolean | Whether the plugin has credentials configured |
| `is_playing` | boolean | Whether music is currently playing |

#### Relationships

| Relationship | Type | Description |
|--------------|------|-------------|
| `track` | spotify_tracks | Currently playing track (null when not playing) |

#### Included Resources

When a track is playing, the response includes the track resource:

| Type | Attributes |
|------|------------|
| `spotify_tracks` | `artist` (string), `song` (string) |

#### Notes

- Spotify status is a **singleton resource** with fixed ID `"current"`
- Track ID is an opaque 16-character hex string derived from the Spotify URI
- Spotify status is **read-only** — `POST`, `PUT`, `PATCH`, `DELETE` return `405 Method Not Allowed`
- When `configured: false`, the frontend should not attempt OAuth authorization
- `configured` is `false` when the config the asking frame shows does not turn Spotify on (its group's config, else the active config; the active config for a request with no frame cookie), or when the client id and secret are missing. The same rule gives `412` on `auth` and `callback`



### Spotify Authorization

Authorization endpoint for initiating Spotify OAuth flow. Returns a JSON:API resource with the authorization URL.

**Endpoint:** `/api/v1/plugins/spotify/auth`

#### Initiate Authorization (GET)

```http
GET /api/v1/plugins/spotify/auth
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": {
    "type": "spotify_auth",
    "id": "current",
    "attributes": {
      "auth_url": "https://accounts.spotify.com/authorize?..."
    }
  }
}
```

**Error Responses:**
- `412 Precondition Failed` — Spotify plugin not configured, or off in the asking frame's config
- `500 Internal Server Error` — Failed to create authorization URL

#### Notes

- The authorization URL includes a server-generated state parameter for CSRF protection
- The state is stored in the user's session and validated on callback
- Frontend should only call this endpoint after receiving `configured: true` from `/status`


### Themes

Themes provide the catalogue of available UI stylesheets. The theme resource has no database row — it is generated from the server-side theme registry.

**Endpoint:** `/api/v1/themes`

#### List Themes (GET)

```http
GET /api/v1/themes?page[number]=1
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": [
    {
      "type": "themes",
      "id": "gallery",
      "attributes": {
        "label": "Gallery",
        "description": "A quiet wall label beside the photo"
      }
    }
  ],
  "links": {
    "first": "/api/v1/themes?page[number]=1",
    "last": "/api/v1/themes?page[number]=1",
    "next": null,
    "prev": null
  },
  "meta": {
    "pagination": {
      "page": 1,
      "pages": 1,
      "count": 1
    }
  }
}
```

#### Theme Attributes

| Attribute | Type | Description |
|-----------|------|--------------|
| `label` | string | Display name shown in the Display tab dropdown |
| `description` | string | One-line description shown as helper text |

#### Notes

- Themes are **read-only** — `POST` returns `405 Method Not Allowed`; there is no detail route (`/api/v1/themes/{id}`) and no filtering or sorting
- Resources appear in registry declaration order
- The `stylesheet` path is deliberately **not** exposed: it is server-side detail resolved directly by the index template, so no static path is ever serialized to a client
- Rejected query parameters: `include`, `fields[themes]`, `sort`, any `filter[...]`, and unknown parameters all return `400 Bad Request`
- The active theme for the frame itself is resolved server-side and arrives with the rendered page; the frame never calls this endpoint


### Tags

Tags are the keywords embedded in library images. They are read on every library scan from EXIF `XPKeywords`, IPTC `Keywords`, XMP `dc:subject`, and XMP `lr:hierarchicalSubject`, and stored once per canonical value.

**Endpoint:** `/api/v1/tags`

#### List Tags (GET)

```http
GET /api/v1/tags?page[number]=1
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": [
    {
      "type": "tags",
      "id": "Mn4Op3Qr2St1Uv0W",
      "attributes": {
        "value": "family",
        "display_value": "Family",
        "usage_count": 12,
        "created": "2026-11-22T15:00:00Z",
        "updated": "2026-11-22T15:00:00Z"
      }
    }
  ],
  "links": {
    "first": "/api/v1/tags?page[number]=1",
    "last": "/api/v1/tags?page[number]=1",
    "next": null,
    "prev": null
  },
  "meta": {
    "pagination": {
      "page": 1,
      "pages": 1,
      "count": 1
    }
  }
}
```

#### Filter by Value

```http
GET /api/v1/tags?filter[value]=Family
```

The value is canonicalized before matching, so `Family`, `FAMILY`, and ` family ` all match the tag `family`. Matching is exact; there is no substring or prefix search.

#### Get Tag (GET)

```http
GET /api/v1/tags/Mn4Op3Qr2St1Uv0W
Accept: application/vnd.api+json
```

Returns a single resource with the same shape as a list item.

#### Tag Attributes

| Attribute | Type | Description |
|-----------|------|--------------|
| `value` | string | Canonical form: control characters removed, Unicode NFC, casefolded, whitespace collapsed (max 200 characters) |
| `display_value` | string | First-seen form with its original casing |
| `usage_count` | integer | Number of non-deleted images that carry this tag |
| `created` | datetime | When the tag was first found |
| `updated` | datetime | Last change to the tag row |

#### Notes

- Tags are **read-only** and system-managed by the library scan. `POST`, `PUT`, `PATCH`, and `DELETE` return `405 Method Not Allowed`
- Resources are ordered by `value`
- Unknown or deleted tag ids return `403 Forbidden`
- Approved query parameters: `page[number]`, `filter[value]`. `sort`, `include`, `fields[tags]`, other `filter[...]` fields, and unknown parameters return `400 Bad Request`
- A tag stays listed after the last image using it loses the keyword; its `usage_count` drops to `0`


### Config library filter

A config links one library filter and has its own filtering switch:

```json
"attributes": { "library_filter_enabled": true, ... },
"relationships": {
  "library_filter": { "data": { "type": "library_filters", "id": "Fq2W8eRt5yUi7oP1" } }
}
```

| `library_filter_enabled` | `library_filter` | Photos shown |
|--------------------------|------------------|--------------|
| `false` | any | All |
| `true` | `null` | All |
| `true` | a filter | Those matching any of its rules (none when it has no live rules) |

- Turning the switch off keeps the link, so turning it on again needs nothing else.
- `PUT` and `POST /api/v1/configs` must send both. A missing or non-boolean `library_filter_enabled` answers `400 validation_error`. A missing `library_filter` answers `400 library_filter_required`; an unknown or deleted filter, or another type, answers `400 library_filter_invalid`. Send `"data": null` for no filter.
- A built-in preset (named `smplFrm` or starting with `smplFrm `) may change both without being copied, like `is_active`. Any other change to a preset is still refused.
- A frame shows its frame group's config, or the active config when it has no group; that config's filter choice decides what `/api/v1/images`, `/api/v1/images_metadata`, image display and preloading serve to the frame. A caller with no frame cookie gets the active config.
- `library_filters` `is_active` reads and writes the active config's `library_filter`; `library_filter_settings` `enabled` reads and writes its `library_filter_enabled` (below).

### Config copies and deletes

- **Saving a preset.** A built-in preset (named `smplFrm` or starting with `smplFrm `) cannot be edited, so saving one creates a custom copy with `POST /api/v1/configs`. Name the preset in the optional `source_config` relationship (`{"data": {"type": "configs", "id": "..."}}`). The copy then takes the preset's `is_active` (the request's is ignored), and every frame group on the preset moves to the copy in the same step, so every frame that showed the preset shows the edit. A `source_config` that is not a preset answers `400 config_invalid`. At the config limit the request answers `400 config_limit_exceeded` and no group moves.
- **Deleting a config.** `DELETE /api/v1/configs/{id}` answers `409 config_in_use` while a frame group shows the config; the `detail` names those groups, the first 5 and then "and N more". Point them at another config first.

### Library Filters

A library filter is a named set of rules. At most one filter is active at a time. Filters are managed here; their rules are managed through [Library Filter Rules](#library-filter-rules). The active filter only takes effect while [Library Filter Settings](#library-filter-settings) has `enabled: true`.

**Endpoint:** `/api/v1/library_filters`

#### Get Library Filter (GET)

```http
GET /api/v1/library_filters/aB3dE5fG7hJ9kL1m
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": {
    "type": "library_filters",
    "id": "aB3dE5fG7hJ9kL1m",
    "attributes": {
      "name": "Frame",
      "description": "Photos for the frame",
      "is_active": true,
      "created": "2026-11-22T15:00:00Z",
      "updated": "2026-11-22T15:00:00Z"
    },
    "relationships": {
      "rules": {
        "data": [
          { "type": "tag_library_filter_rules", "id": "Zx9Yw8Vu7Ts6Rq5P" }
        ]
      }
    }
  }
}
```

`GET /api/v1/library_filters` returns a paginated list of the same resources, ordered by `name`.

#### Create Library Filter (POST)

```http
POST /api/v1/library_filters
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "library_filters",
    "attributes": { "name": "Frame", "description": "Photos for the frame" }
  }
}
```

Returns `201 Created` with the new resource. A new filter has no rules, so it cannot be created active.

#### Update Library Filter (PUT)

Full replacement: `name` is required, an omitted `description` becomes `""`, and an omitted `is_active` becomes `false`. Setting `is_active` to `true` deactivates any other active filter in the same request.

```http
PUT /api/v1/library_filters/aB3dE5fG7hJ9kL1m
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "library_filters",
    "id": "aB3dE5fG7hJ9kL1m",
    "attributes": { "name": "Frame", "is_active": true }
  }
}
```

#### Delete Library Filter (DELETE)

`DELETE /api/v1/library_filters/{id}` returns `204 No Content`. The filter and its rules are soft-deleted. A filter that any config links answers `409 library_filter_in_use` and is kept. Turning a config's filtering off does not release it: remove the filter from every configuration that uses it first (`PUT` each with `"library_filter": {"data": null}`). The error's `detail` names them:

```json
{
  "errors": [
    {
      "status": "409",
      "code": "library_filter_in_use",
      "detail": "A configuration uses this library filter. Remove it from these configurations first: custom-20261216120000, smplFrm"
    }
  ]
}
```

#### Library Filter Attributes

| Attribute | Type | Description |
|-----------|------|--------------|
| `name` | string | Required, max 100 characters, unique among filters that are not deleted |
| `description` | string | Optional, max 200 characters |
| `is_active` | boolean | Whether the active config links this filter. `true` on `PUT` links it to the active config; photos are filtered only while filtering is on. `false` unlinks it when it is linked, which shows every photo |
| `created` | datetime | Creation time |
| `updated` | datetime | Last change |

#### Relationships

- `rules` — read-only list of the filter's live rule identifiers. Each identifier carries the rule's own type (for example `tag_library_filter_rules`). A `rules` value sent on `POST` or `PUT` is ignored.

#### Errors

| Status | Code | When |
|--------|------|------|
| `400` | `validation_error` | `name` missing or too long, or a field has the wrong type |
| `400` | `unique_name` | Another filter that is not deleted already uses the name |
| `400` | `rule_required` | `is_active: true` on a filter with no live rules |
| `403` | `forbidden` | Unknown or deleted filter id |
| `405` | `method_not_allowed` | `PATCH` |
| `409` | `library_filter_in_use` | `DELETE` of a filter that a config links; `detail` names those configs |

#### Notes

- Approved query parameters: `page[number]`, `filter[is_active]` (`true` or `false`). Anything else returns `400 invalid_query_parameter`
- Changing filters never starts a background task


### Library Filter Rules

A rule is one condition of a library filter. Rules are polymorphic: the JSON:API `type` names the rule type and cannot change after creation. An image matches a filter when it matches at least one of the filter's rules.

| Type | Matches an image when |
|------|------------------------|
| `tag_library_filter_rules` | The image carries the referenced tag (exact canonical value) |

**Endpoint:** `/api/v1/library_filter_rules`

#### Create Tag Rule (POST)

```http
POST /api/v1/library_filter_rules
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "tag_library_filter_rules",
    "relationships": {
      "library_filter": { "data": { "type": "library_filters", "id": "aB3dE5fG7hJ9kL1m" } },
      "tag": { "data": { "type": "tags", "id": "Mn4Op3Qr2St1Uv0W" } }
    }
  }
}
```

**Response (201 Created):**
```json
{
  "data": {
    "type": "tag_library_filter_rules",
    "id": "Zx9Yw8Vu7Ts6Rq5P",
    "attributes": {
      "created": "2026-11-22T15:00:00Z",
      "updated": "2026-11-22T15:00:00Z"
    },
    "relationships": {
      "library_filter": { "data": { "type": "library_filters", "id": "aB3dE5fG7hJ9kL1m" } },
      "tag": { "data": { "type": "tags", "id": "Mn4Op3Qr2St1Uv0W" } }
    }
  }
}
```

#### Update Rule (PUT)

Full replacement with the same body shape plus `data.id`. Both relationships are required. The `tag` may change; `library_filter` must stay the same.

#### Delete Rule (DELETE)

`DELETE /api/v1/library_filter_rules/{id}` returns `204 No Content` and soft-deletes the rule. Deleting the last live rule of the active filter deactivates that filter.

#### List Rules (GET)

```http
GET /api/v1/library_filter_rules?filter[library_filter]=aB3dE5fG7hJ9kL1m
```

Returns live rules in creation order. Approved query parameters: `page[number]`, `filter[library_filter]` (filter id), `filter[rule_type]` (for example `tag`).

#### Errors

| Status | Code | When |
|--------|------|------|
| `400` | `unknown_rule_type` | `POST` with a `type` that is not a known rule type |
| `400` | `type_mismatch` | `PUT` with a `type` different from the rule's type |
| `400` | `library_filter_required` | `relationships.library_filter` missing |
| `400` | `library_filter_immutable` | `PUT` with a different `library_filter` |
| `400` | `tag_required` | Tag rule without `relationships.tag` |
| `400` | `tag_not_found` | Referenced tag is unknown or deleted |
| `400` | `duplicate_rule` | The filter already has a live rule for that tag |
| `403` | `forbidden` | Unknown or deleted rule id, or unknown or deleted parent filter |
| `405` | `method_not_allowed` | `PATCH` |

#### Notes

- Rules expose no attributes besides timestamps; the tag text is reached through the `tag` relationship
- `include` is not supported
- Changing rules never starts a background task


### Library Filter Settings

A single settings row turns library filtering on or off for the active config. It is created on install and addressed by its own id. `enabled` is the active config's `library_filter_enabled`: a `PUT` sets it and never changes the linked filter.

| `enabled` | Active config's filter | Images served |
|-----------|------------------------|---------------|
| `false` | any | All images |
| `true` | none | All images |
| `true` | one with no live rules | None |
| `true` | set | Images matching any of its rules |

"Served" covers `/api/v1/images` (list, detail, display), `/api/v1/images_metadata`, image caching, and preloading. The library scan always ingests every image and its tags, whatever the setting. A change takes effect on the next request; no rescan is needed.

**Endpoint:** `/api/v1/library_filter_settings`

#### Get Settings (GET)

```http
GET /api/v1/library_filter_settings
Accept: application/vnd.api+json
```

Returns a paginated list containing exactly one resource:

```json
{
  "data": [
    {
      "type": "library_filter_settings",
      "id": "U8aqql6jkMmU7qoS",
      "attributes": {
        "enabled": false,
        "created": "2026-11-22T15:00:00Z",
        "updated": "2026-11-22T15:00:00Z"
      }
    }
  ]
}
```

`GET /api/v1/library_filter_settings/{id}` returns the same resource.

#### Update Settings (PUT)

```http
PUT /api/v1/library_filter_settings/U8aqql6jkMmU7qoS
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "library_filter_settings",
    "id": "U8aqql6jkMmU7qoS",
    "attributes": { "enabled": true }
  }
}
```

`enabled` is required and must be a boolean; it is the only writable attribute.

#### Notes

- `POST`, `PATCH`, and `DELETE` return `405 Method Not Allowed`
- Unknown ids return `403 Forbidden`
- Approved query parameters: `page[number]` only
- Changing the setting never starts a background task



### Frames

A frame is one display: a browser on a device that opened the frame page (`/`). The first time a browser opens the page without a frame cookie, the server creates a `pending` frame and sets an HttpOnly cookie, `smplfrm_frame`, holding a random credential. The server stores only a SHA-256 hash of it. API requests never create a frame.

Registration runs the shared anonymous rate limit (`SMPL_FRM_THROTTLE_ANON_RATE`) first. Over the rate, the page still loads, but no frame is created and no cookie is set; the browser is registered on a later load.

The page puts the frame's id (not a secret) in `<body data-frame-id="...">`. On plain http the cookie can be read by anyone sniffing the network; use https where that matters.

`PUT /api/v1/frames/{id}` edits a frame (below). `POST`, `PATCH` and `DELETE` answer `405`.

#### List Frames (GET)

```http
GET /api/v1/frames?page[number]=1
Accept: application/vnd.api+json
```

**Response (200 OK):**
```json
{
  "data": [
    {
      "type": "frames",
      "id": "aB3dE5fG7hJ9kL1m",
      "attributes": {
        "name": "Tablet (Safari) 4KQ7MZ",
        "description": "",
        "device_type": "tablet",
        "keep_awake": true,
        "touch_enabled": true,
        "created": "2026-12-12T18:01:10Z",
        "updated": "2026-12-12T18:01:10Z"
      },
      "relationships": {
        "group": { "data": { "type": "frame_groups", "id": "Qw2Er4Ty6Ui8Op0A" } },
        "status": { "data": { "type": "frame_statuses", "id": "Hs7Jk8Lm9Np0Qr1S" } },
        "state": { "data": { "type": "frame_states", "id": "Zt4Yu6Io8Pa0Sd2F" } }
      }
    }
  ]
}
```

Pending frames come first, then frames by name. `filter[state]` takes `pending`, `active` or `blocked` and matches the frame's current state. `filter[group]` takes a group id, or `none` for frames with no group. `GET /api/v1/frames/{id}` returns one frame. The `state` relationship points at the frame's current state (see Frame States); the state values are not repeated here. A value lives on one of `frames`, `frame_states` and `frame_statuses`, never on two.

`device_type` is read from the User-Agent at registration: `phone`, `tablet`, `desktop`, `tv` or `unknown`. iPad Safari sends a Mac User-Agent by default, so an iPad reads as `desktop`. A new frame's flags come from its device type:

| `device_type` | `keep_awake` | `touch_enabled` |
|---------------|--------------|-----------------|
| `phone`, `tablet`, `desktop`, `unknown` | on | on |
| `tv` | on | off |

Frames registered before this keep their flags. The page passes `keep_awake` to the frame as `data-keep-awake`; nothing on the frame reads `touch_enabled` yet.

#### Edit a Frame (PUT)

```http
PUT /api/v1/frames/aB3dE5fG7hJ9kL1m
Content-Type: application/vnd.api+json

{
  "data": {
    "type": "frames",
    "id": "aB3dE5fG7hJ9kL1m",
    "attributes": {
      "name": "Kitchen",
      "description": "By the window",
      "device_type": "tablet",
      "keep_awake": true,
      "touch_enabled": true
    },
    "relationships": {
      "group": { "data": { "type": "frame_groups", "id": "Qw2Er4Ty6Ui8Op0A" } }
    }
  }
}
```

A complete PUT: every attribute above and the `group` relationship are required; send `"data": null` for no group. `name` is 1-100 characters and unique among frames; `description` is up to 200. The flags are stored as sent: a new `device_type` does not reset them. A frame picks up the change on its next request. `status` and `state` are read-only.

| Status | Code | When |
|--------|------|------|
| `400` | `validation_error` | an attribute is missing, too long or of the wrong type |
| `400` | `frame_name_taken` | another frame uses the name |
| `400` | `frame_group_invalid` | `group` is missing or names no group |
| `403` | | unknown frame id |

### Frame Groups

A frame group names a set of frames that all show one config. A frame is in at most one group; a frame with no group shows the active config. Several groups may share a config, and a group may show the active config.

```http
GET /api/v1/frame_groups?page[number]=1
GET /api/v1/frame_groups/Qw2Er4Ty6Ui8Op0A
POST /api/v1/frame_groups
PUT /api/v1/frame_groups/Qw2Er4Ty6Ui8Op0A
DELETE /api/v1/frame_groups/Qw2Er4Ty6Ui8Op0A
```

```json
{
  "data": {
    "type": "frame_groups",
    "id": "Qw2Er4Ty6Ui8Op0A",
    "attributes": { "name": "Downstairs", "created": "...", "updated": "..." },
    "relationships": {
      "config": { "data": { "type": "configs", "id": "Zx1Cv3Bn5Mm7Kk9J" } },
      "frames": { "data": [{ "type": "frames", "id": "aB3dE5fG7hJ9kL1m" }] }
    }
  }
}
```

- `POST` and `PUT` need `name` (1-100 characters, unique) and the `config` relationship (not null).
- `frames` is read-only, and is ignored if sent on `POST` or `PUT`. A frame joins or leaves a group through its own `group` (Edit a Frame).
- `DELETE` answers `204`. The group is removed for good, and its frames become ungrouped, so they show the active config.
- The list is ordered by name. It takes no `filter[...]` parameter; one answers `400 invalid_query_parameter`. `PATCH` answers `405`.
- There is no limit on the number of groups for now.

| Status | Code | When |
|--------|------|------|
| `400` | `config_invalid` | `config` is missing, null or names no config |
| `400` | `frame_group_name_taken` | another group uses the name |
| `403` | | unknown group id |

#### Frame Statuses (GET)

```http
GET /api/v1/frame_statuses?page[number]=1
GET /api/v1/frame_statuses?filter[frame]=aB3dE5fG7hJ9kL1m
GET /api/v1/frame_statuses/Hs7Jk8Lm9Np0Qr1S
```

One status per frame, with its own id. It links back to its frame:

```json
{
  "data": {
    "type": "frame_statuses",
    "id": "Hs7Jk8Lm9Np0Qr1S",
    "attributes": {
      "health": "asleep",
      "last_seen": "2026-12-13T20:41:07Z",
      "last_ip": "192.168.1.42",
      "user_agent": "Mozilla/5.0 (Macintosh; ...)",
      "reported_at": "2026-12-13T20:40:12Z",
      "fullscreen": "1",
      "display_mode": "browser",
      "visibility": "hidden",
      "wake_lock_api": "0",
      "lock": "none",
      "video": "playing",
      "video_time": "advancing",
      "video_muted": "0",
      "video_loop": "manual",
      "video_visible": "1",
      "video_pip": "0"
    },
    "relationships": {
      "frame": { "data": { "type": "frames", "id": "aB3dE5fG7hJ9kL1m" } }
    }
  }
}
```

- The status fields hold the latest value the frame sent in its `X-Smplfrm-Display` header (`display_mode` is the header's `standalone` key). No history is kept. A field is `null` until reported.
- The keep-awake fields (`wake_lock_api` to `video_pip`) are kept only for frames with `keep_awake` on; such a frame does not send them, and the server drops them if sent.
- `last_seen`, `last_ip` and `user_agent` are written at most once a minute per frame. `last_ip` is the direct peer address; proxy headers are not trusted.
- Until API authentication exists, every caller that can reach the server can read each frame's `last_ip` and `user_agent`.
- `health` is worked out on read: `stale` when the frame has not been seen for longer than 3 photo refresh intervals or 120 seconds, whichever is longer; otherwise `asleep` when its page was last hidden; otherwise `ok`.
- The list is in the same order as `frames`.

#### Frame States (GET)

```http
GET /api/v1/frame_states?filter[frame]=aB3dE5fG7hJ9kL1m
GET /api/v1/frame_states/Zt4Yu6Io8Pa0Sd2F
```

The states of one frame. A state has its own id, separate from the frame's. A state change adds a new state, so past states are kept; the newest is the frame's current state, and the list is newest first. Registration creates the first state, `pending`; for now nothing changes it. The frame learns its own frame id from `<body data-frame-id="...">`; the state id is not in the page.

```json
{
  "data": [
    {
      "type": "frame_states",
      "id": "Zt4Yu6Io8Pa0Sd2F",
      "attributes": {
        "state": "pending",
        "approved_at": null,
        "pairing_code": null,
        "pairing_expires_at": null,
        "settings_version": "3f9a1c07b2e45d68"
      },
      "relationships": {
        "frame": { "data": { "type": "frames", "id": "aB3dE5fG7hJ9kL1m" } }
      }
    }
  ]
}
```

- `filter[frame]` is required on the collection. A missing filter answers `400` with code `filter_required`. An unknown frame id gives an empty list.
- `GET /api/v1/frame_states/{id}` returns one state. An unknown id answers `403`.
- `filter[frame]` is the only query parameter, and it is accepted on the collection only; on `GET /api/v1/frame_states/{id}` any query parameter answers `400` with code `invalid_query_parameter`. The list is not paged. The response is sent with `Cache-Control: no-store`. `POST`, `PUT`, `PATCH` and `DELETE` answer `405`.
- `state` is `pending`, `active` or `blocked`; `approved_at` is when that state approved the frame, or `null`. Name and flags are on the frame and in the page, not here. `pairing_code` and `pairing_expires_at` are always `null` for now.
- `settings_version` is 16 hex characters for a `pending` or `active` state, and `null` for `blocked`. It changes when the config the frame shows is switched or saved, when the frame changes group, when one of its flags is flipped, or when the server is upgraded. A frame reads it once at load as its baseline and every 60 seconds after; a different value means its page is out of date, and it reloads at its next photo change. The page itself carries no copy. It is not a secret.

#### Access

These routes have no access control yet: any caller that can reach the server can read them. Access control comes with API authentication for every `/api/v1` route.



### Spotify OAuth Callback (Protocol Exempt)

OAuth2 callback handler for Spotify authorization. **Not a JSON:API endpoint.**

**Endpoint:** `/api/v1/plugins/spotify/callback`

```http
GET /api/v1/plugins/spotify/callback?code=...&state=...
```

Handles OAuth2 callback from Spotify. Returns HTML page or redirect on success.

**Error Responses:**
- `400 Bad Request` — Missing authorization code (HTML error page)
- `403 Forbidden` — Invalid state parameter (HTML error page)
- `412 Precondition Failed` — Plugin not configured, or off in the asking frame's config (HTML error page)
- `500 Internal Server Error` — Token exchange failed (HTML error page)

### Setup (first run)

> **Design, not built yet.** Today there is no setup flow. None of the routes below exists yet.

The first account is made in four calls. Setup makes no session. Login is the only route that makes one, so more first-run steps can be added later without forcing a login.

| Step | Call | Who | Result |
|------|------|-----|--------|
| 1 | `POST /api/v1/setups` with `setup_code` | Anyone, while no admin exists | `201` `setups` with `expires`. Sets the `smplfrm_setup` cookie (the setup grant). No user, no session. |
| 2 | `POST /api/v1/users` with `username` | The holder of a valid grant | `201` `users`. The user has no password yet and has the `admin` role at once. |
| 3 | `PUT /api/v1/passwords/{id}` with `new_password` | The holder of the same grant | `200` `passwords`. The password is set, the grant ends and setup is closed. The caller is not logged in. |
| 4 | `POST /api/v1/login` | Anyone | `201` `sessions`. |

**No admin exists** means that no user has the `admin` role together with a usable password. The role is given at step 2, so a run that stops before step 3 would leave an admin with no password. Such a user does not count as an admin:
- Steps 1 to 3 stay open, and step 2 deletes the passwordless user of an abandoned run before it makes the new one.
- Login refuses a user with no usable password with `401` `invalid_credentials`, the same answer as a wrong password.
- `user` and `admin` routes keep answering `401` `setup_required`.
- If two browsers run setup at the same time, the grant whose user was replaced fails at step 3 with `403` `forbidden`.

**The setup grant** is the `smplfrm_setup` cookie:
- A 43-character random value. The server keeps only its SHA-256 hash. `HttpOnly`, `SameSite=Lax`, `Path=/`, and `Secure` only when `SMPL_FRM_PROTOCOL=https://`.
- It lasts 30 minutes from step 1 (`Max-Age=1800`) and is never extended. It ends when step 3 succeeds, when the 30 minutes pass, or when its user is deleted or replaced.
- It is not a session: there is no session row and no `smplfrm_session` cookie. It opens only `POST /api/v1/users` and `PUT /api/v1/passwords/{id}` for the user it created, and only while no admin exists.
- It allows 10 calls to those two routes, whether they succeed or not. The 11th answers `429` `rate_limited`, with `Retry-After` set to the seconds until the grant ends.
- All three setup writes need `X-CSRFToken` and pass the `Origin` check (see [Authentication](#authentication)).

**A page reload in the middle of setup** goes back to the code step. The grant cookie is `HttpOnly`, so the page cannot read it and does not try to resume. A new `POST /api/v1/setups` with the right code makes a new grant, and step 2 replaces the passwordless user of the old run.

**The setup code.** A short random code that proves the person at the setup screen can read the server's log, so that person controls the host. The web service makes it at each start while no admin exists. It has at least 8 characters from the pairing alphabet, and the database keeps only a hash, so every worker accepts it. The service prints the code once in its log. Each new start prints a new code, and the old one stops working. Find it with `docker compose logs smpl_frm`. If the line has scrolled away, `docker compose restart smpl_frm` prints a new one. After an admin exists, no code is made. The field is `setup_code`, not `code`, because the pairing code is a different secret.

#### Create Setup (POST)

`POST /api/v1/setups` trades the setup code for a setup grant. Scope: `anonymous`, only while no admin exists. The request needs `X-CSRFToken` and the `smplfrm_csrf` cookie.

```http
POST /api/v1/setups
Accept: application/vnd.api+json
Content-Type: application/vnd.api+json
X-CSRFToken: 6gYk…
```

```json
{
  "data": {
    "type": "setups",
    "attributes": {
      "setup_code": "K7Q4MZ2P"
    }
  }
}
```

**Response (201 Created):** sets `smplfrm_setup` (`Max-Age=1800`) and sends `Cache-Control: no-store`. It sets no `smplfrm_session` and does not change `smplfrm_csrf`.

```json
{
  "data": {
    "type": "setups",
    "id": "Gr4nTAb9Cd2Ef5Gh",
    "attributes": {
      "expires": "2026-12-29T22:11:07Z"
    }
  }
}
```

| Attribute | Type | Access | Description |
|-----------|------|--------|-------------|
| `setup_code` | string | write-only | The code from the server log. Case, spaces and dashes are ignored. The only attribute the request may carry. Never returned. |
| `expires` | string | read-only | When the grant ends: 30 minutes after the call, in UTC. |
| `id` | string | read-only | A 16-character random id of the grant. It is not the cookie value. |

**Errors:**

| Status | Code | When |
|--------|------|------|
| `400` | `validation_error` | `setup_code` is missing or blank, or another member is present. Not counted as a wrong code. |
| `403` | `setup_code_invalid` | The code is wrong. After 5 wrong codes in 15 minutes setup is locked for 15 minutes. |
| `403` | `csrf_failed` | A missing or wrong `X-CSRFToken`, or a wrong `Origin`. |
| `403` | `forbidden` | An admin exists, so setup is closed. This is `403`, not `404`, and not `401`: setup is anonymous only while no admin exists. |
| `429` | `rate_limited` | The 6th try during the lock. `Retry-After` is 900 right after the lock, then counts down. |
| `503` | `service_unavailable` | The counter cannot be read. |

Order of checks: media type, query, CSRF, closed, rate limit, body shape, setup code.

#### Create the First User (POST)

`POST /api/v1/users` creates the first user and gives it the `admin` role in one transaction. Scope: the setup grant only. Every other caller, a logged-in admin and a call with no credential included, gets `403` `forbidden`. An admin adding more users is not built. The request needs `X-CSRFToken` and the cookies `smplfrm_csrf` and `smplfrm_setup`.

```json
{
  "data": {
    "type": "users",
    "attributes": {
      "username": "admin@example.com"
    }
  }
}
```

**Response (201 Created):** sends `Cache-Control: no-store` and sets no session cookie. The user has no usable password until step 3.

```json
{
  "data": {
    "type": "users",
    "id": "Us4rAb9Cd2Ef5GhJ",
    "attributes": {
      "username": "admin@example.com"
    },
    "relationships": {
      "roles": {
        "data": [{ "type": "roles", "id": "admin" }]
      }
    }
  }
}
```

`username` is an email address of at most 150 characters, stored in lower case. The role cannot be sent: `id`, `relationships` and any other attribute, a `password` included, answer `400` `validation_error`.

| Status | Code | When |
|--------|------|------|
| `400` | `validation_error` | `username` is missing or blank, or another member is present. |
| `400` | `username_invalid` | The value is not an email address or is longer than 150 characters (`Enter a valid email address.`), or the lower-cased address belongs to another user (`This email address is already in use.`). The passwordless user of an abandoned run is not another user: it is replaced. The answer changes nothing. |
| `403` | `forbidden` | No valid grant: no cookie, a wrong, expired or deleted grant, or an admin exists. |
| `403` | `csrf_failed` | A missing or wrong `X-CSRFToken`, or a wrong `Origin`. |
| `405` | `method_not_allowed` | `PUT`, `PATCH` and `DELETE` on the collection. |
| `429` | `rate_limited` | The grant has made 10 calls. `Retry-After` is set. |
| `503` | `service_unavailable` | The grant's call count cannot be read. |

Order of checks: media type, query, CSRF, grant, rate limit, body shape, username rules, address in use.

#### Set the First Password (PUT)

`PUT /api/v1/passwords/{id}` under the setup grant sets the password of the user the grant created. `{id}` is that user's id. Any other id, or a grant with no user yet, answers `403` `forbidden`. The request is a complete `PUT`: `type`, `id`, `new_password` and the `user` relationship are required, and `user` must equal `{id}`. A change of password by a logged-in user is documented later.

```http
PUT /api/v1/passwords/Us4rAb9Cd2Ef5GhJ
Accept: application/vnd.api+json
Content-Type: application/vnd.api+json
X-CSRFToken: 6gYk…
```

```json
{
  "data": {
    "type": "passwords",
    "id": "Us4rAb9Cd2Ef5GhJ",
    "attributes": {
      "new_password": "correct horse battery staple"
    },
    "relationships": {
      "user": { "data": { "type": "users", "id": "Us4rAb9Cd2Ef5GhJ" } }
    }
  }
}
```

**Response (200 OK):** sends `Cache-Control: no-store` and clears the grant cookie (`Max-Age=0`). The caller is not logged in. The `passwords` resource has no attributes, because both password attributes are write-only.

```json
{
  "data": {
    "type": "passwords",
    "id": "Us4rAb9Cd2Ef5GhJ",
    "relationships": {
      "user": { "data": { "type": "users", "id": "Us4rAb9Cd2Ef5GhJ" } }
    }
  }
}
```

- `new_password` is 12 to 256 characters and passes the password validators. A weak password answers `400` `password_invalid` with the pointer `/data/attributes/new_password`.
- `current_password` is not accepted here: it answers `400` `validation_error` (`Unknown attribute.`).
- If the request carries `smplfrm_frame` naming a live `pending` frame, that frame becomes `active`. In any other case the frame is not touched and the call still succeeds.
- A request that carries a valid session follows the rules of a logged-in password change, and the grant is ignored.
- With neither a session nor a grant the answer is `401`, as for any `user` route.

Order of checks: media type, query, CSRF, grant and `{id}`, rate limit, body shape, password rules.

#### Notes

- Never returned: the setup code, the grant value or its hash, a password or a hash.
- A wrong code is the only thing that counts toward the setup lock. Calls under a grant count toward its 10-call limit.
