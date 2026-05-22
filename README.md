<h1>
  <img src="https://cdn.simpleicons.org/facebook/000000/ffffff" alt="" height="28" align="center">
  &nbsp;Facebook Page Photo Poster
</h1>

A long-running Docker container that, on a schedule, picks a random entry from a local `quotes.json`, fetches the matching image from a Backblaze B2 bucket, publishes it as a photo post on a Facebook Page via the Graph API, and then removes both the entry from the JSON and every version of the image from B2.

Each entry in `quotes.json` must include at least `image` (the object key in the B2 bucket) and `caption` (the post text). All other fields are ignored.

## Architecture

- **One container**, started once, kept alive by `restart: unless-stopped`.
- Inside it, [supercronic](https://github.com/aptible/supercronic) fires `python -m facebook_poster` on a schedule defined in [`crontab`](./crontab).
- Schedule times are interpreted in the container's timezone, set via `TZ` in `docker-compose.yml` (default: `Asia/Kolkata`).
- One post per cron firing. Default schedule = every 90 minutes from 09:30 to 21:30 IST (9 posts/day: 09:30, 11:00, 12:30, 14:00, 15:30, 17:00, 18:30, 20:00, 21:30).

## How it differs from the Threads poster

Facebook's `POST /{page-id}/photos` endpoint publishes in a **single call**: pass `url`, `caption`, and `published=true` and Facebook fetches the image server-side, attaches the caption, and publishes immediately. No media-container / wait-then-publish dance like the Threads Graph API. That means there is no `MEDIA_WAIT_SECONDS` knob here.

The container also expects a **Page access token** (long-lived, retrieved via `GET /{user-id}/accounts` after exchanging for a long-lived user token), not a user token. The required permissions are `pages_manage_posts`, `pages_read_engagement`, and `pages_show_list`.

## Published image

```
ghcr.io/cosmicpush/facebook-api-posting:latest
```

CI pushes three tags on every push to `master`:
- `latest` — the most recent master build
- `sha-<short>` — pinned to commit
- `master-YYYYMMDD-HHMMSS` — pinned to build time

Built for `linux/amd64` and `linux/arm64`.

## One-time VPS setup

Assume VPS user `ubuntu`, working directory `/home/ubuntu/facebook-api-posting/`.

```bash
mkdir -p /home/ubuntu/facebook-api-posting
cd /home/ubuntu/facebook-api-posting

# Fetch only the compose file from the repo (you don't need the rest on the VPS)
curl -fsSLO https://raw.githubusercontent.com/cosmicpush/facebook-api-posting/master/docker-compose.yml

# Place quotes.json inside a 'data' subdirectory (the directory, not the
# file, is what gets bind-mounted — single-file bind mounts break atomic
# rewrites of quotes.json).
mkdir -p data
touch data/quotes.json
# The container runs as uid 10001 internally — give it write permission
sudo chown -R 10001:10001 data

# Create .env (see "Configuration" below)
nano .env
```

## Configuration (`.env`)

```dotenv
# === Facebook Graph API (required) ===
FACEBOOK_PAGE_ACCESS_TOKEN=
FACEBOOK_PAGE_ID=
FACEBOOK_GRAPH_API_VERSION=v25.0

# === Backblaze B2 (required) ===
B2_BUCKET=12amstories
B2_KEY_ID=
B2_APPLICATION_KEY=
B2_PREFIX=facebook/

# === Host directory containing quotes.json (required for the bind mount) ===
QUOTES_HOST_DIR=/home/ubuntu/facebook-api-posting/data

# === Tuning (optional) ===
FACEBOOK_PRESIGN_EXPIRATION_SECONDS=900

# === Telegram notifications (optional) ===
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

You do **not** need to set `QUOTES_JSON_PATH`, `LOCKFILE_PATH`, or `TZ` in `.env` — `docker-compose.yml` sets them.

### Getting a long-lived Page access token

1. In the Graph API Explorer, generate a short-lived **user** token with `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`.
2. Exchange it for a long-lived user token:
   ```
   GET /v25.0/oauth/access_token
     ?grant_type=fb_exchange_token
     &client_id={app-id}
     &client_secret={app-secret}
     &fb_exchange_token={short-lived-user-token}
   ```
3. Call `GET /v25.0/{user-id}/accounts?access_token={long-lived-user-token}` to retrieve a list of Pages you manage. Each Page's `access_token` in that response is a **long-lived Page access token** (does not expire as long as the user token's session is valid).
4. Drop that Page token into `FACEBOOK_PAGE_ACCESS_TOKEN` and the corresponding numeric Page ID into `FACEBOOK_PAGE_ID`.

## Pull and start

```bash
docker compose pull            # fetch :latest from GHCR
docker compose up -d           # start the container detached
docker compose logs -f         # follow the logs
```

The container is now alive. Supercronic will fire `python -m facebook_poster` at every scheduled time and you'll see each run in the logs.

If GHCR access requires login (e.g. the package is private):

```bash
echo "$GITHUB_TOKEN" | docker login ghcr.io -u cosmicpush --password-stdin
```

## Common operations

```bash
# Trigger a post immediately (one-shot, doesn't disturb the daemon)
docker compose exec poster python -m facebook_poster

# View recent logs
docker compose logs --tail=200 poster

# Update to a newer image after a master push
docker compose pull && docker compose up -d

# Stop the container (will not auto-restart until you `up` again)
docker compose down

# Edit the schedule — change `crontab` in the repo, push to master,
# then on the VPS:
docker compose pull && docker compose up -d
```

## Changing the schedule

Edit [`crontab`](./crontab) in this repo:

```cron
# every two hours instead of every hour
30 9,11,13,15,17,19,21 * * * python -m facebook_poster

# or run only at 10:30 and 18:30
30 10,18 * * * python -m facebook_poster
```

Push to master → CI builds a new image → on the VPS `docker compose pull && docker compose up -d`.

## Changing the timezone

Edit `TZ:` in `docker-compose.yml`. Any IANA timezone (`Asia/Kolkata`, `UTC`, `America/New_York`, …) works.

## Pinning a different Graph API version

Set `FACEBOOK_GRAPH_API_VERSION` in `.env` (default `v25.0`). Meta releases new versions roughly twice a year; each version is supported for about two years. Bump explicitly when you've reviewed the changelog.

## Building locally (for testing changes before pushing)

```bash
docker build -t facebook-poster:dev .
QUOTES_HOST_DIR=$(pwd)/data \
docker compose -f docker-compose.yml up -d
```

…or override the image temporarily with `image: facebook-poster:dev` in compose.

## How a successful post is processed

1. Acquire a lockfile (`/var/lock/facebook_poster/...`) — concurrent firings exit silently.
2. Pick a random entry from `quotes.json`.
3. HEAD the entry's image in B2. Missing? Prune the stale entry and exit non-zero.
4. Generate a presigned URL.
5. `POST /v{ver}/{page-id}/photos` with `url`, `caption`, `published=true`, `access_token`. Single round-trip publish.
6. Remove the entry from `quotes.json` (atomic write via temp file + `os.replace` + `fsync`).
7. Purge every B2 version of the image via `list_object_versions` + `delete_objects` with each `VersionId` — bypasses the lifecycle rule entirely so no ghost data lingers.

## Repo layout

```
.
├── .github/workflows/docker-publish.yml   # CI: build + push to GHCR on master
├── Dockerfile                              # multi-stage; pulls supercronic, installs deps
├── crontab                                 # supercronic schedule
├── docker-compose.yml                      # deploy unit for the VPS
├── requirements.txt
└── facebook_poster/                        # Python source
    ├── __init__.py
    ├── __main__.py
    ├── b2_storage.py
    ├── config.py
    ├── facebook_api.py
    ├── main.py
    └── quotes_store.py
```
