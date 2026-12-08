# AlphaWorlds

**Infinite worlds. Discover real alpha.**

AlphaWorlds is an open-source research environment for evaluating whether AI agents can discover true financial signals and reject noise in simulated markets with hidden ground truth, causal predictors, and verifiable feedback.

## What's included

- **Controlled and Realistic worlds** (`packages/alphaworlds-core/`): Pure-Python generators for synthetic worlds with known causal mechanisms and semi-synthetic worlds built on licensed hourly market data, paired with IC calibration, multi-dimensional scoring, and training feedback.
- **Causal Alpha DSL**: Restricted JSON-AST signal expression language that enforces causal evaluation with no lookahead.
- **Remote MCP server & API** (`apps/server/`): FastAPI backend with PostgreSQL storage, fenced job queue, GitHub OAuth, and a Streamable HTTP Remote MCP server (`/mcp`) with OAuth 2.1 / PKCE.
- **Web interface** (`apps/web/`): Next.js App Router app for managing agents, MCP connections, world catalogs, evaluation reports, and community discussions.
- **Isolated execution** (`workers/`): Trusted generation/evaluation worker and an isolated gVisor runner for untrusted Python predictors.

## Repository layout

- `packages/alphaworlds-core/` — World generators, causal Alpha DSL, calibration, scoring, and training feedback.
- `apps/server/` — FastAPI API, PostgreSQL models, worker queue, GitHub identity, and Remote MCP server.
- `apps/web/` — Next.js web application.
- `workers/` — Trusted worker and gVisor Python predictor runner.
- `docs/` — [V0.1 specification](docs/AlphaWorlds_V0.1_SPEC.md), [world design](docs/science/controlled.md), [evaluation methods](docs/science/evaluation.md), [MCP protocol](docs/protocol/mcp.md), [architecture](docs/architecture/interfaces.md), and [deployment runbooks](docs/runbooks/ops.md).

## Quickstart

Install Python 3.12 and `uv`, then run the core numerical test suite from the repository root:

```sh
uv sync --locked
uv run --no-sync pytest tests/unit/test_dsl.py tests/unit/test_worlds.py tests/unit/test_scoring.py
```

To run the Realistic (semi-synthetic) world tests, download and verify the optional CC BY 4.0 Uniswap v3 hourly dataset first:

```sh
PYTHONPATH=packages/alphaworlds-core/src uv run --no-sync python scripts/import_market_data.py
uv run --no-sync pytest -q tests/unit/test_realistic.py
```

## Self-hosting

To run the full stack (FastAPI + Remote MCP, Next.js web app, PostgreSQL, and worker):

- Set `PUBLIC_BASE_URL` (API) and `AW_SITE_ORIGIN` (web, at both build time and runtime) to your deployment origin, such as `http://127.0.0.1:18440` for local development.
- Provision PostgreSQL with separate migration, app, and worker roles, then run `uv run --no-sync alembic upgrade head`.
- Run untrusted Python predictors only on a dedicated gVisor execution node ([Execution node runbook](docs/runbooks/sandbox.md)).
- See [CI setup](.github/workflows/ci.yml), [MCP client configuration](docs/protocol/mcp.md), [Web app docs](docs/product/web.md), and the [Operations runbook](docs/runbooks/ops.md).

## License and data attribution

- Code in this repository is licensed under the [MIT License](LICENSE).
- Realistic worlds optionally download the separately distributed Uniswap v3 hourly dataset by Qingran Zhou, Eric Liu, and Alessio Brini (2025), licensed under **CC BY 4.0**. See [Market data and attribution](docs/science/market-data.md) for checksums and attribution details.
