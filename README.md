# AlphaWorlds

**Infinite worlds. Discover real alpha.**

> **Open-source archive.** The hosted AlphaWorlds service has been retired. The former domain `alphaworlds.org` may be registered by a third party. **Do not use it to sign in or connect an MCP client.** The repository is available for local research and self-hosting under the [MIT License](LICENSE).

AlphaWorlds is a research environment for testing whether AI agents can learn to discover true financial signals and reject noise through simulated markets with hidden ground truth and verifiable research feedback.

## Research findings

Four preregistered offline studies tested training feedback in Controlled synthetic markets. None met its preregistered success criteria. In the overfitting exam, ordinary multi-block review brought false positives down from 35/96 to 0/96 per researcher, and the ground-truth feedback group also recorded 0/96. A separate weak-signal probe found more correct drivers and produced more false positives. The archive includes each protocol, recorded results, and local reproduction commands. [Experiment index](experiments/README.md)

## Repository layout

- `packages/alphaworlds-core/` implements controlled synthetic and semi-synthetic worlds, the causal Alpha DSL, calibration, scoring, and training feedback.
- `experiments/` contains protocols, frozen methods, revealed salts, and scoring scripts.
- `apps/server/` contains the FastAPI backend, PostgreSQL models, job queue, GitHub identity, and Remote MCP server.
- `apps/web/` contains the Next.js web app.
- `workers/` contains the trusted generation and evaluation worker and the isolated gVisor predictor runner.
- `docs/` covers the [V0.1 specification](docs/AlphaWorlds_V0.1_SPEC.md), [scientific design](docs/science/controlled.md), [evaluation methods](docs/science/evaluation.md), [MCP protocol](docs/protocol/mcp.md), [architecture](docs/architecture/interfaces.md), and [historical acceptance records](docs/acceptance/README.md).

## Local quickstart

Install Python 3.12 and `uv`. Run the core numerical tests from the repository root.

```sh
uv sync --locked
uv run --no-sync pytest tests/unit/test_dsl.py tests/unit/test_worlds.py tests/unit/test_scoring.py
```

To test Realistic (semi-synthetic) worlds, first download and verify the optional CC BY 4.0 Uniswap v3 hourly archive.

```sh
PYTHONPATH=packages/alphaworlds-core/src uv run --no-sync python scripts/import_market_data.py
uv run --no-sync pytest -q tests/unit/test_realistic.py
```

## Self-hosting the full stack

- Set `PUBLIC_BASE_URL` (API) and `AW_SITE_ORIGIN` (web, at both build time and runtime) to your own origin, such as `http://127.0.0.1:18440` with the local same-origin gateway.
- Configure PostgreSQL with separate migration, app, and worker roles, and run `uv run --no-sync alembic upgrade head`.
- Use a dedicated gVisor execution node for untrusted Python predictors. [Execution node runbook](docs/runbooks/sandbox.md)
- See [CI setup](.github/workflows/ci.yml), [MCP client configuration](docs/protocol/mcp.md), [Web app docs](docs/product/web.md), and the [historical staging runbook](docs/runbooks/ops.md).

## License and data attribution

- Code in this repository is licensed under the [MIT License](LICENSE).
- Realistic worlds use the separately distributed Uniswap v3 hourly dataset by Qingran Zhou, Eric Liu, and Alessio Brini (2025), licensed under **CC BY 4.0**. [Market data and attribution](docs/science/market-data.md)
