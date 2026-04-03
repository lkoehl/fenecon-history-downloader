# FENECON History Downloader

Automated downloader for daily FENECON portal reports.

This project logs into the FENECON portal, opens the history view, selects a day, downloads the original report file, and stores it on disk without modifying the file contents.

It is designed for unattended operation on Docker hosts such as a Raspberry Pi, NAS, or Linux server.

## What It Does

- Downloads missing daily reports from the FENECON portal
- Automatically catches up if the job did not run for one or more days
- On the first full run, backfills older historical days until the portal no longer provides a usable report
- Reuses a persisted browser login session when possible
- Reuses a single browser session for multi-day catch-up runs
- Stores exports in `EXPORT_DIR/YYYY/MM`
- Stores screenshots and HTML dumps for failures in `ARTIFACTS_DIR`

## Current Behavior

The default `download` command is not limited to "yesterday" anymore.

It now works like this:

- If reports are missing between the oldest known available day and yesterday, they are downloaded automatically.
- If no historical backfill has been completed yet, the downloader keeps moving backwards day by day until the portal no longer provides a usable report.
- The downloader stores state locally so later runs only fetch missing days.

## How State Is Stored

The downloader keeps two small state files in the export directory:

- `.fenecon_state.json`
  Tracks whether the initial historical backfill is complete, the oldest available day found so far, and the latest successful day.
- `.fenecon_browser_state.json`
  Stores the Playwright browser session state so a later run can often skip logging in again.

These files must stay on persistent storage. If you delete them, the downloader may behave like a fresh installation and start historical discovery again.

## Requirements

- A valid FENECON portal account
- No MFA in the login flow
- A single FEMS for the account
- Docker for production use, or Python 3.11+ for local development

## Directory Layout

Expected runtime directories:

- `exports/`
  Report files and state files
- `artifacts/`
  Failure screenshots, HTML dumps, and optional traces

Example output:

```text
exports/
  .fenecon_browser_state.json
  .fenecon_state.json
  2026/
    04/
      fenecon_export_2026-04-02_report.xlsx
      fenecon_export_2026-04-03_report.xlsx
```

## Configuration

Copy the example environment file first:

```bash
cp .env.example .env
```

Required variables:

- `FENECON_PORTAL_EMAIL`
- `FENECON_PORTAL_PASSWORD`
- `FENECON_BASE_URL`

Recommended values:

```env
FENECON_PORTAL_EMAIL=you@example.com
FENECON_PORTAL_PASSWORD=replace-me
FENECON_BASE_URL=https://portal.fenecon.de/login
EXPORT_DIR=/data/exports
ARTIFACTS_DIR=/data/artifacts
TIMEZONE=Europe/Berlin
RUN_TIME=04:00
HEADLESS=true
LOGIN_TIMEOUT_SECONDS=45
DOWNLOAD_TIMEOUT_SECONDS=60
RETRY_DELAY_SECONDS=10
FENECON_DEBUG_TRACE=false
```

Optional selector overrides are available if the portal DOM changes:

- `FENECON_EMAIL_SELECTOR`
- `FENECON_PASSWORD_SELECTOR`
- `FENECON_SUBMIT_SELECTOR`
- `FENECON_HISTORY_SELECTOR`
- `FENECON_DAY_SELECTOR`
- `FENECON_DATE_TRIGGER_SELECTOR`
- `FENECON_DATE_INPUT_SELECTOR`
- `FENECON_DATE_APPLY_SELECTOR`
- `FENECON_DOWNLOAD_SELECTOR`

## Docker Usage

Build the image:

```bash
docker build -t fenecon-history-downloader:latest .
```

Run one manual catch-up job:

```bash
docker run --rm \
  --env-file .env \
  -v "$(pwd)/exports:/data/exports" \
  -v "$(pwd)/artifacts:/data/artifacts" \
  fenecon-history-downloader:latest download --verbose
```

Run a single explicit date:

```bash
docker run --rm \
  --env-file .env \
  -v "$(pwd)/exports:/data/exports" \
  -v "$(pwd)/artifacts:/data/artifacts" \
  fenecon-history-downloader:latest download --date 2026-04-02 --verbose
```

Important:

- Keep the `exports` volume persistent.
- The state files and browser session state are stored there.
- If you change the volume path or delete the files, the downloader may start historical discovery again.

## Docker Compose

The included Compose file starts the internal scheduler:

```bash
docker compose up -d --build
```

Current `docker-compose.yml` behavior:

- Builds the image locally
- Mounts `./exports` to `/data/exports`
- Mounts `./artifacts` to `/data/artifacts`
- Starts the container with `schedule`
- Restarts automatically unless stopped

Logs:

```bash
docker compose logs -f
```

## Scheduler Behavior

The internal scheduler waits until `RUN_TIME` in `TIMEZONE`, then runs the same catch-up logic as the manual `download` command.

Example:

- `RUN_TIME=04:00`
- `TIMEZONE=Europe/Berlin`

At `2026-04-03 04:00`, the downloader considers `2026-04-02` the newest expected report day.

If several days are missing, it downloads all of them in one run.

## Local Development

Create a virtual environment and install the package:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m playwright install chromium
```

Run locally:

```bash
set -a
source .env
set +a
EXPORT_DIR=./exports ARTIFACTS_DIR=./artifacts download_yesterday download --verbose --headful
```

Notes:

- Local default paths are `./exports` and `./artifacts`
- Docker default paths are `/data/exports` and `/data/artifacts`
- `--headful` is useful for debugging locally
- In Docker, headful mode runs through `xvfb` and is not visible on your desktop

## Portainer Deployment

The easiest production deployment in Portainer is a Stack.

If the project already exists on the Raspberry Pi at `/opt/fems`, use a stack like this:

```yaml
services:
  fenecon-downloader:
    image: fenecon-history-downloader:latest
    container_name: fenecon-downloader
    env_file:
      - /opt/fems/.env
    volumes:
      - /opt/fems/exports:/data/exports
      - /opt/fems/artifacts:/data/artifacts
    command: ["schedule"]
    restart: unless-stopped
```

Recommended host paths on the Raspberry Pi:

- `/opt/fems/.env`
- `/opt/fems/exports`
- `/opt/fems/artifacts`

Important for Portainer:

- Use absolute host paths, not `./exports`
- Build the image on the Raspberry Pi first, or pull it from a registry
- Keep `/opt/fems/exports` persistent

## Efficient Session Reuse

The downloader is optimized to avoid unnecessary portal traffic:

- One catch-up run uses one browser session for all days
- It does not open a new browser window for every single day
- It tries to reuse the saved browser login state across separate runs

Limits:

- Separate process starts still create a new browser process
- If the portal invalidates the stored session, the downloader logs in again automatically
- A completely stateless deployment will lose these optimizations

## Failure Artifacts

On failure, the downloader writes debugging artifacts to `ARTIFACTS_DIR`:

- `error_*.png`
- `error_*.html`
- optional `trace_*.zip` if `FENECON_DEBUG_TRACE=true`

These files are the first place to look when a selector stops matching or the portal behavior changes.

## Troubleshooting

### No files appear in `exports`

Likely causes:

- login failed
- history page changed
- report button exists but the portal returned no usable data
- volumes are not mounted correctly

Check:

- container logs
- `artifacts/error_*.png`
- `artifacts/error_*.html`

### Docker keeps starting from scratch

Usually this means the export volume is not persistent.

Verify that these files survive container recreation:

- `exports/.fenecon_state.json`
- `exports/.fenecon_browser_state.json`

### The portal opens but does not download a file

Possible reasons:

- the selected day has no usable report
- the portal returned a history error message
- the report button selector no longer matches the real DOM

In that case inspect the latest HTML dump and screenshot.

### Local run works, Docker run fails

Common causes:

- `.env` still contains local paths instead of container paths
- Docker image was not rebuilt after code changes
- mounted directories are missing or not writable

## Commands Summary

Manual catch-up:

```bash
download_yesterday download
```

Single date:

```bash
download_yesterday download --date 2026-04-02
```

Verbose local debug:

```bash
download_yesterday download --verbose --headful
```

Start scheduler:

```bash
download_yesterday schedule
```

## Limitations

- No MFA support
- Assumes one FEMS per account
- Works against the current observed FENECON portal structure
- Does not transform report files into CSV or JSON
- Does not send notifications

## Repository Name

Suggested repository name:

```text
fenecon-history-downloader
```
