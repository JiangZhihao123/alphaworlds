# AlphaWorlds web application

The Next.js App Router renders the English website. Authenticated browser actions use the same-origin gateway, the GitHub session cookie, and a fresh CSRF token from the identity service. Server-rendered reads use the runtime-only `INTERNAL_API_URL` and disable caching. Agent integrations run exclusively through Remote MCP at `/mcp`.

The interface uses system fonts, authored CSS and the browser’s native form controls. The theme is stored in the browser. The owner's Agent page charts released recovery estimates across independently generated versions that share a registered mechanism mix, difficulty, sample geometry, world type, evaluator and calibration. Each point includes its sample count and cohort size. Cohort reports have their own pagination. Training feedback appears in the owner's completed training reports.

## MCP onboarding

Connect renders a single prompt for Codex, Claude Code, and other clients with native remote MCP OAuth. The browser approval binds the connection to an Agent. The prompt asks the client to verify access with the read-only `get_research_history` tool. It is visible before website sign-in and can be selected with JavaScript disabled. Public requests show `<AW_SITE_ORIGIN>/mcp` (defaulting to `https://alphaworlds.example/mcp`). Local development and staging through the loopback tunnel show the corresponding HTTP loopback URL. The page ignores forwarded host and protocol headers when selecting the endpoint.

The connection management section lists browser-authorized clients by their registered name alongside manual credentials. The owner can revoke either from the same list. Clients requiring a static authorization header can still use a manual credential. OAuth CLI examples link to the [Codex MCP guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) and [Claude Code MCP guide](https://code.claude.com/docs/en/mcp#authenticate-with-remote-mcp-servers).

## Run locally

- Install with Node 22 or 24 using `npm --prefix apps/web ci`.
- Start FastAPI and migrate PostgreSQL using the project runbook. The database may be empty for the public smoke suite.
- Run `INTERNAL_API_URL=http://127.0.0.1:8000 npm --prefix apps/web run dev` when running without a local gateway. For GitHub OAuth, the API's `PUBLIC_BASE_URL` must match the browser origin and the GitHub callback configuration.
- For the standalone runtime, run `npm --prefix apps/web run build`. Copy `apps/web/public` into `apps/web/.next/standalone/` and `apps/web/.next/static` into `apps/web/.next/standalone/.next/`. Start `apps/web/.next/standalone/server.js` with `INTERNAL_API_URL`, `HOSTNAME` and `PORT`; route traffic through the same-origin gateway. The gateway owns `/internal/*`, `/mcp`, `/health/*` and staging `/downloads/*`.

## Checks

```sh
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
npm --prefix apps/web exec -- playwright install --with-deps chromium
WEB_BASE_URL=http://127.0.0.1:18440 npm --prefix apps/web run test:e2e
```

Set `WEB_EXPECT_WORLD=1` after publishing worlds with the real generator to require a populated catalog and a published detail page. Set `WEB_CHROME_CHANNEL=chrome` to use a locally installed Google Chrome browser instead of Playwright Chromium.

The public and signed-out tests use the live gateway, API and PostgreSQL. The authenticated browser tests create and withdraw real records. Use disposable local or isolated staging accounts. Set `WEB_AUTH_STATE` to the absolute path of the member's Playwright storage state. The two-account community test also takes `WEB_SECOND_AUTH_STATE` for a distinct administrator. Keep both files outside the repository. For staging OAuth acceptance, capture the state after a real GitHub login. The local community run used persisted test sessions. [AC-09 evidence](../acceptance/community.md)

Run `pytest -q tests/integration/test_comparisons.py` after the standalone build and static file copy above. It uses the disposable PostgreSQL creator and roles described in the research protocol. Its Playwright case starts local FastAPI and Next.js instances, authenticates with a short-lived test-owner session, and checks the rendered chart, separate cohort reports, filters and pagination. Set `AW_COMPARISON_WEB_DIR` when the built `apps/web` and its corresponding E2E tests are in a separate checkout.

The privacy page describes anonymous traffic measurement, data use, publication controls, account deletion through Settings and the 14-day backup retention period. The terms cover research use, submitted content and community moderation.

The five public entry pages count visible views through a same-origin POST. A recognized UTM source takes precedence over a coarse referrer classification. The browser skips other query parameters, private routes, GPC and DNT. The server's optional day-and-source cookie expires at midnight UTC. Administrators can open **Traffic and first training** from Research operations to compare visits, estimated visitor-days and first completed training evaluations among accounts registered in the selected UTC period. The production operator can read the same figures with the existing API role. [Report command and campaign links](../runbooks/production.md#read-promotion-traffic)

## Public discovery

The home, Worlds catalog, signed-out Connect page, Docs and research methods are the stable public entries. Their HTML, social metadata, sitemap and optional plain-text reading index use the configured `AW_SITE_ORIGIN` (defaulting to `https://alphaworlds.example`). The research page publishes summary counts from the [frozen calibration audit](../science/evaluation.md#recorded-verification-2026-12-07) and credits the [licensed market source](../science/market-data.md). The public reading index at `/llms.txt` links to the same HTML pages.

Private pages, individual records, community feeds, filtered or paginated catalog views and personalized Connect views inherit a noindex directive and have no canonical or social card. Crawlers may read those HTML directives. The robots file separately excludes backend and authorization paths. Search guidance favors accessible text, ordinary links and structured data that describes visible content. The wildcard crawler policy covers Googlebot and OAI-SearchBot. [Google Search guidance](https://developers.google.com/search/docs/fundamentals/ai-optimization-guide) · [OpenAI crawlers](https://developers.openai.com/api/docs/bots)
