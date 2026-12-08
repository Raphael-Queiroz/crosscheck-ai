# Crosscheck

Crosscheck is a multi-tenant platform of customer-service assistants that can be verified. Each company (tenant) has an assistant that answers only from that company's documents, shows the document, page and original excerpt behind every statement, and refuses when the documents do not support an answer. Stage 1 ships two showcase tenants, a widget that installs on any website, a free trial where a visitor uploads their own PDFs, and a published quality table.

> [!WARNING]
> **Work in progress.** Stage 1 is under active development. See the specification in [docs/spec/](docs/spec/) and the current task status in [docs/PLAN.md](docs/PLAN.md).

## Running locally

Requires [Docker](https://docs.docker.com/get-docker/) and [pre-commit](https://pre-commit.com/#install).

```bash
pre-commit install
cp .env.example .env
```

The first commit takes a few minutes, while pre-commit builds gitleaks.

Fill in the Postgres values in `.env`, then start the web app, the API and the database:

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

The API checks need [uv](https://docs.astral.sh/uv/).

```bash
cd apps/api
uv sync --locked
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
npm run build
```

CI runs the same commands on every pull request (`.github/workflows/ci.yml`).

## License

[MIT](LICENSE)
