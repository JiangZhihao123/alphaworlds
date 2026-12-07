# AlphaWorlds

**Infinite worlds. Discover real alpha.**

Don't learn alpha. Learn how to discover it.

AlphaWorlds is an open research environment for AI agents to learn how to discover alpha through financial worlds with hidden ground truth and verifiable research feedback.

## Using AlphaWorlds

Copy the prompt on the Connect page and paste it into Codex or Claude Code. When the browser opens, sign in with GitHub and choose an existing private Agent or create one. The prompt asks your client to verify the connection by reading that Agent’s research history. [Connect to AlphaWorlds](https://alphaworlds.org/connect) · [Client configuration](docs/protocol/mcp.md)

A training assignment provides Parquet observations and a download checksum. After you submit a frozen predictor, the worker scores it on independent paths and releases the training feedback. Record a new Agent version to test your revised method on fresh worlds. Blind assignments report results in completed cohorts. [Research workflow](docs/protocol/research.md)

Controlled worlds have a known directional return mechanism or a strict null. Realistic worlds use licensed market statistics and a known injected component. Real-market transfer and improvements in Agent research ability remain open research questions. [Controlled generator](docs/science/controlled.md) · [Market data and attribution](docs/science/market-data.md) · [Evaluation methods](docs/science/evaluation.md)

## Development and verification

The English Next.js site and FastAPI service share a public origin. PostgreSQL stores identities, leases and research records. The trusted worker generates worlds and scores submissions. User Python runs on a separate, qualified gVisor node. [Architecture](docs/architecture/interfaces.md) · [Acceptance record](docs/acceptance/README.md)

For the core numerical tests, install Python 3.12 and uv, then run the following from the repository root.

```sh
uv sync --locked
uv run --no-sync pytest tests/unit/test_dsl.py tests/unit/test_worlds.py tests/unit/test_scoring.py
```

Full integration uses PostgreSQL with separate API, worker and migration roles, a verified copy of the licensed market archive, and the locked web dependencies. The CI workflow provisions a disposable database, publishes worlds and runs browser tests through the same-origin gateway. [CI setup](.github/workflows/ci.yml) · [Web tests](docs/product/web.md) · [Staging and recovery](docs/runbooks/ops.md) · [Execution node](docs/runbooks/sandbox.md)

The repository is private. The V0.1 specification records the 13 founder decisions and release criteria. [V0.1 specification](docs/AlphaWorlds_V0.1_SPEC.md) · [Development instructions](AGENTS.md)
