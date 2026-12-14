# stagehand

Private infrastructure monitor for hosts **talos** (local) and **hermes** (remote over SSH): Django + PostgreSQL dashboard for host metrics, Docker containers, and GitHub Actions self-hosted runners, with one section per host.

## Overview

**stagehand** collects metrics from three sources and stores them in PostgreSQL:

- **Host** — CPU, memory, load, disk, and network via `psutil` (local) or `/proc` over SSH (remote)
- **Docker** — container status, health, and resource usage via the local read-only Docker socket, or `ssh://` for remote hosts
- **GitHub Actions** — self-hosted runner idle/active/offline state via the GitHub REST API
- **Runner job history** — every job on our runners (queued → started → finished) from the Actions runs/jobs API, powering the runner timeline, queue-wait p50/p95, pass rate, and per-workflow stats. Completed runs are fetched once; the dashboard's history filters default to successful jobs (running jobs always show)

On **talos**, this monitors the four lattice-runner registrations (`talos-1`…`talos-4`)
for repo `travisprol0/lattice-log`. lattice-log CI uses those runners plus **host**
Postgres at `127.0.0.1:5432`; the production app on Render (https://latticelog.com)
is separate. stagehand’s own Compose Postgres is only for the monitor DB (not CI).

A Django dashboard renders server-side HTML fragments (HTMX) with Tailwind CSS and Alpine.js for polling, dark mode, and a container logs modal. Historical CPU and memory trends are drawn as inline SVG charts from `MetricSnapshot` rows.

## Local development

### Quick start

```bash
chmod +x start.sh
./start.sh
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) for the dashboard.

`start.sh` creates a venv, installs dependencies, copies `.env.example` → `.env` on first run, starts Postgres in Docker on **port 5433**, runs migrations, and launches `runserver`.

Use `./start.sh --collector` to also run the metrics collector in the background so the dashboard populates automatically.

Other flags: `./start.sh --no-migrate`, `HOST=0.0.0.0 PORT=8000 ./start.sh`.

### Setup without starting the server

```bash
chmod +x scripts/setup.sh
./scripts/setup.sh
source .venv/bin/activate
python manage.py runserver
```

### Manual setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
docker compose up -d db    # or: sudo docker compose up -d db
python manage.py migrate
python manage.py runserver
```

Use the venv — Ubuntu does not provide a global `python` command.

### Collect metrics locally

Run a single collection iteration:

```bash
python manage.py collect_metrics --once
```

Run the collector loop (same command the Compose `collector` service uses):

```bash
python manage.py collect_metrics
```

Override the interval with `--interval` or `METRICS_INTERVAL_SECONDS` in `.env`.

### Docker permission fix

If Docker says `permission denied`, `setup.sh` retries with `sudo`. One-time fix so you don't need sudo:

```bash
sudo usermod -aG docker $USER
# log out and back in
```

## Docker Compose

Run the full stack on talos (PostgreSQL, Gunicorn web, metrics collector):

```bash
cp .env.example .env
# Set SECRET_KEY. Compose sets ALLOWED_HOSTS=* so LAN IP access works.
# Optional: GITHUB_TOKEN, GITHUB_ORG or GITHUB_REPO
make up
# or: docker compose up --build
```

Open [http://localhost:8000/](http://localhost:8000/) (or `http://talos:8000/` on the host).

| Service | Role |
|---------|------|
| `db` | PostgreSQL 16 with persistent volume |
| `web` | Django + Gunicorn; runs migrations and `collectstatic` on start |
| `collector` | `collect_metrics` loop |

For local-only tweaks (e.g. `DEBUG=1`), copy `docker-compose.override.yml.example` to `docker-compose.override.yml`.

Host-only development can still use `docker compose up -d db` plus `runserver` (see Local development above).

### Security checklist

- Docker socket is mounted **read-only** (`:ro`) on `web` and `collector` only — never on `db`.
- The socket is used internally by the Python Docker SDK; it is not exposed on the host network.
- Set `DEBUG=0` in production compose (default in `docker-compose.yml`).
- Provide `GITHUB_TOKEN` via `.env` / `env_file` at runtime — never bake secrets into the image.
- `.env` is listed in `.dockerignore` and excluded from the build context.

## Environment variables

Copy [`.env.example`](.env.example) to `.env` and adjust values. Never commit `.env`.

| Variable | Default | Description |
|----------|---------|-------------|
| `SECRET_KEY` | — | Django secret key (required in production) |
| `DEBUG` | `False` | Django debug mode (`True`/`1`/`yes` to enable) |
| `ALLOWED_HOSTS` | `*` in Compose | Host header allowlist (`*` so LAN IP access works) |
| `DATABASE_URL` | — | Optional Postgres URL (overrides `POSTGRES_*`) |
| `POSTGRES_DB` | `stagehand` | Database name |
| `POSTGRES_USER` | `stagehand` | Database user |
| `POSTGRES_PASSWORD` | `stagehand` | Database password |
| `POSTGRES_HOST` | `localhost` | Database host (`db` inside Compose network) |
| `POSTGRES_PORT` | `5433` | Database port (`5432` inside Compose network) |
| `HOST_NAME` | `talos` | Name of the local host (the machine stagehand runs on) |
| `REMOTE_HOSTS` | — | Comma-separated remote host names to monitor, e.g. `hermes` (unset = local only) |
| `REMOTE_<NAME>_SSH` | — | SSH target for each remote host, `user@address`, e.g. `REMOTE_HERMES_SSH=twelvetwo@192.168.50.65` (required per name) |
| `TIME_ZONE` | `America/New_York` | Display timezone for chart clocks (storage stays UTC) |
| `METRICS_INTERVAL_SECONDS` | `10` | Collector and HTMX poll interval |
| `GITHUB_TOKEN` | — | GitHub PAT for runner API (collector skips if unset) |
| `GITHUB_ORG` | — | Organization slug for org-level runners |
| `GITHUB_REPO` | — | `owner/repo` for repo-level runners; on talos use `travisprol0/lattice-log` |
| `HEAVY_STALL_MINUTES` | `15` | Minutes a lattice-log heavy CI request may wait while Talos is idle before the Talos card shows "Heavy CI idle" (error after 60) |
| `GITHUB_API_URL` | `https://api.github.com` | GitHub API base URL |
| `DOCKER_HOST` | local socket | Docker daemon URL (optional) |

### Remote hosts (hermes)

Each name in `REMOTE_HOSTS` gets its own dashboard section: host metrics, containers and the runners whose names start with `<name>-` (e.g. `hermes-1`). Local runners (`talos-*`) stay in the talos section; a runner whose name matches no host falls back to the local host.

Requirements, all on the machine running the `collector` service (talos):

- Key-based SSH works non-interactively: `ssh <REMOTE_HERMES_SSH> true` succeeds from talos. Compose mounts `~/.ssh` read-only into the collector at `/root/.ssh`, so the default key and `known_hosts` are used. The host key must already be in `known_hosts` (connect once interactively); unknown hosts are rejected, not trusted on first use.
- The remote user can run Docker (`docker` group). That group is root-equivalent on the remote host, so the key is effectively root there. Keep it to the stagehand collector only.
- The remote host is Linux (metrics are read from `/proc`).

If a remote host stops answering, its section shows an **unreachable** error in the alert list with the last error and the age of its last good data. The page keeps rendering; the other hosts are unaffected.

### GitHub self-hosted runners

Runners only appear if the collector can list them via the GitHub API. That means:

1. **`GITHUB_TOKEN`** is set in `.env` (and the `collector` service sees it if using Compose).
2. **Scope matches registration** — on talos use `GITHUB_REPO=travisprol0/lattice-log` and leave `GITHUB_ORG` empty (lattice-runner registers at repo level). Org-wide runners would use `GITHUB_ORG` instead.
3. **Collector is running** — `./start.sh --collector`, or the Compose `collector` service.

Each collect cycle **deletes** `GitHubRunner` rows whose `runner_id` is no longer
returned by GitHub (offline ghosts after re-registration get new ids). If GitHub
still lists offline duplicate `talos-N` entries, prune them in lattice-runner
(`scripts/prune_offline_runners.py`) first — stagehand mirrors GitHub.

Verify configuration:

```bash
python manage.py check_github_runners
```

Classic PAT scopes: `repo` for repo-level runners; `admin:org` for org-level runners. Fine-grained tokens need Actions read on the repo or org.

`web` / `collector` bake code into `stagehand:local` with **no source bind-mount**.
After pulling stagehand changes on talos, rebuild and recreate (restart is not enough):

```bash
cd ~/stagehand
git pull
docker compose build collector
docker compose up -d --force-recreate collector
# also rebuild web when templates/views change:
# docker compose build web && docker compose up -d --force-recreate web
```

Local-dev collector only: restart `./start.sh --collector` after `.env` edits.

## Running tests

Install dev dependencies once (into the project venv):

```bash
.venv/bin/pip install -r requirements-dev.txt
```

Run the full suite:

```bash
make test          # .venv pytest
make cov           # same + coverage; opens nothing — report is htmlcov/index.html
make lint          # .venv ruff
```

Coverage is local only (`pytest-cov`). Source is `monitor`, omitting tests and migrations. `make cov` writes a terminal summary and `htmlcov/index.html`.

Do not run system `pytest` — it is not installed. Use `make test` / `make cov`, or `.venv/bin/pytest`.

Unit tests mock Docker and GitHub — no real socket or token is required.

Tickets 003+ were implemented TDD-first. See `local-development/AGENT-CHECKLIST.md` for the workflow.

## Architecture

Django app `monitor` runs a `collect_metrics` management command (or Compose `collector` service) that registers pluggable collectors for host, Docker, and GitHub metrics. Each iteration upserts current state on `Host`, `DockerContainer`, and `GitHubRunner` models and appends `MetricSnapshot` time-series rows. The web tier serves a dashboard and HTMX fragment routes that read from PostgreSQL; the browser polls fragments every `METRICS_INTERVAL_SECONDS` without a full page reload. Compose deploys `web` and `collector` with a read-only Docker socket mount and injects secrets via `env_file` at runtime.

## Makefile targets

| Target | Command |
|--------|---------|
| `make start` | `./start.sh` — bootstrap + runserver |
| `make setup` | `./scripts/setup.sh` — venv, deps, Postgres, migrate (no server) |
| `make migrate` | `python manage.py migrate` |
| `make test` | `./scripts/test.sh` |
| `make cov` | coverage + `htmlcov/index.html` |
| `make lint` | `ruff check .` and `ruff format --check .` |
| `make up` | `docker compose up --build` |
| `make down` | `docker compose down` |

Planning tickets live under `local-development/` (gitignored locally).
