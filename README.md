# Project Template

> Start a new project with structure, CI, secret scanning and container builds already in place.

> [!WARNING]
> **Work in progress.** The app runs locally, CI checks every pull request and `main` is protected. The deployment comes next (see [Roadmap](#roadmap)).

## The problem

Every new project needs the same groundwork before the first feature: a repository layout, protection against leaked secrets, CI, container images and a deployment path. Doing it by hand each time is slow, and each project ends up slightly different.

## What it does

This repository is a GitHub template. A project created from it starts with:

- A secret scanner (gitleaks) that runs before every commit
- A `.env.example` that lists the configuration keys, without values
- A pull request template: what, why, how to test
- Working rules for Claude Code in `CLAUDE.md`
- A FastAPI service with a `/health` route that queries Postgres
- A Next.js page that shows whether the API and the database are up
- A `docker-compose.yml` that starts the web app, the API and the database with one command
- A CI workflow that runs lint, type check and tests on every pull request, and publishes both container images to ghcr.io on every merge to `main`

Planned: deployment from CI to the server.

## Architecture

```
apps/
  api/    FastAPI (Python 3.12), with a /health route that queries Postgres
  web/    Next.js (TypeScript), with a page that shows the API status
docs/     architecture diagram (planned)
docker-compose.yml    web, API and Postgres
```

`GET /health` runs `SELECT 1` on Postgres. It answers `200` when the database responds and `503` when it does not.

The web server calls `/health` on every page load and renders the result. The browser never talks to the API directly. The web server reads the API address from the `API_URL` environment variable when it runs, so the same image works in any environment.

The diagram will be added to `docs/`.

## Security

- Secrets live only in `.env` (ignored by Git) and in the server's environment variables.
- gitleaks runs as a pre-commit hook and blocks commits that contain secrets.
- GitHub secret scanning and push protection are enabled on the repository.

## Tech stack

- **Next.js (TypeScript):** web front end
- **FastAPI (Python 3.12):** API
- **Postgres (`pgvector/pgvector` image):** database, ready for vector search
- **uv:** Python dependencies, locked in `uv.lock`
- **Docker Compose:** runs the whole stack with one command
- **GitHub Actions and ghcr.io:** CI and container images

## Running locally

Requires [Docker](https://docs.docker.com/get-docker/) and [pre-commit](https://pre-commit.com/#install).

```bash
pre-commit install
cp .env.example .env
```

The first commit takes a few minutes, while pre-commit builds gitleaks.

Fill in the values in `.env`, then start the web app, the API and the database:

```bash
docker compose up --build
```

Open http://localhost:3000. The page shows "API is up".

To check the API directly:

```bash
curl http://localhost:8000/health
```

The answer is `{"status":"ok","database":"ok"}`.

## Tests

The API checks need [uv](https://docs.astral.sh/uv/). They do not need a running database.

```bash
cd apps/api
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

The web checks need [Node.js](https://nodejs.org/) 24.

```bash
cd apps/web
npm ci
npm run lint
npm run typecheck
```

CI runs the same commands on every pull request (`.github/workflows/ci.yml`). On every merge to `main` it also builds the two images and publishes them as `ghcr.io/<owner>/<repository>-api` and `ghcr.io/<owner>/<repository>-web`, tagged `latest` and with the commit hash.

## Roadmap

- [x] Baseline files: README, `.gitignore`, `.env.example`, gitleaks pre-commit hook, pull request template, `CLAUDE.md`
- [x] API: FastAPI with `/health` querying Postgres, tests, Dockerfile, `docker-compose.yml`
- [x] Web: Next.js page that shows the API status, lint, type check, Dockerfile
- [x] CI: lint, type check and tests on every pull request; image build and publish to ghcr.io on merge to `main`
- [x] Branch protection on `main`: pull request and green CI required
- [ ] Deployment from CI to the server

## License

[MIT](LICENSE)
