# AC-01 · GitHub identity on staging

AC-01 passed on 2026-12-07 (UTC) against the us-2 staging release `d9d4f10c385ccd8ce03d733efc3f538bf585154e`, schema `0004_execution`, through `http://127.0.0.1:18440` over the loopback SSH tunnel.

## Observed

- In the daily Chrome profile, verified the signed-in `JiangZhihao123` account and registered the dedicated `AlphaWorlds Staging` OAuth app. Read back the homepage `http://127.0.0.1:18440` and the exact redirect URI `http://127.0.0.1:18440/internal/auth/github/callback` on the settings page. Wildcard redirect matching and device flow were off. [GitHub app settings](https://github.com/settings/applications/4091297)
- SSH reached `us-2` and the staging PostgreSQL service was running. On that host, loopback port `18440` refused connections for `/`, `/internal/me`, and `/internal/auth/github`. At 10:31 UTC the gateway service was still inactive and the port had no listener.
- The staging host established verified TLS connections to `github.com` and `api.github.com`. The bare authorization endpoint returned HTTP 302 and the API root returned HTTP 200. These checks covered host egress.
- GitHub generated a dedicated client secret without further account verification. The first-party copy control supplied it directly to the restricted staging environment over SSH. At 10:31 UTC, `/etc/alphaworlds-staging/app.env` contained exactly one nonempty value for each OAuth variable, retained `root:root` ownership and mode `0600`, and used the requested `PUBLIC_BASE_URL`. The one-time secret display was closed and the clipboard cleared after transfer.
- At 10:53 UTC, the deployed gateway was reachable over the SSH loopback tunnel with schema `0004_execution`. Default Chrome displayed the staging sign-in link. On the deployed `/internal/auth/github`, a separate HTTP probe observed a 302 to the HTTPS GitHub authorization endpoint, the exact loopback callback URI, S256 PKCE, state and no requested scopes. The temporary loopback cookie was HttpOnly and SameSite=Lax with a 600-second lifetime.
- In Default Chrome, GitHub displayed **Authorize AlphaWorlds Staging** for `JiangZhihao123` with **Public data** access. After consent, the callback returned to signed-in `/connect`. `/internal/me` verified the account and the ordinary `user` role. It was used as an internal staging test account.
- Created `AC-01 staging Codex` (`697904a2-9da0-4370-aca5-29303f54d8cb`) and `AC-01 staging Claude` (`9a5227f6-3198-4439-897b-dcfcfb6758a2`) with the real website. Both persisted as private with automatic activity disabled.
- Minted one ordinary MCP credential per Agent. Each credential read its own initial version and returned `NOT_FOUND` when asked for the other Agent's version. The successful history traces were `2a2cdf00-a384-485e-8e75-04826c9e746d` and `f0ad4f5b-c039-4562-adbb-7d17f3d8f74e`. The denied traces were `a852549a-cc44-4c30-894b-1d305be2bf2c` and `1f37cab1-4705-4f40-9934-5eaf2f362866`.
- Revoked each original credential through the staging browser. The subsequent MCP HTTP pair was `401, 200` after the first revoke and `401, 401` after both. First-pair traces were `217f800a-ba8a-48e7-b2ed-dfdaa7237f03` and `8cd0856c-7366-4c0e-9ec4-f344b4beff20`. Second-pair traces were `d8cc9ded-52cd-4296-bf6d-7e1ed95c4b46` and `7c17dc68-184a-4f5d-a0bc-6bcc2cb7e8cf`.
- Signed out through Settings. Both the browser context and a separate replay of the formerly valid cookie returned an anonymous `/internal/me`. Reusing the old cookie on `/internal/agents` returned `401`, trace `863d5ab6-6874-4363-a141-a69ea3056428`. The single-origin Playwright state file was deleted.

## AC-09 community integration

Three tests passed on a disposable, UTF-8 PostgreSQL 16.11 instance using checkout `b7fe643d064c57a89d59e04e4025c67d90a4f0f0`. The independently seeded account sessions exercised cross-account discussion and comment ownership, idempotent likes, reporting and administrator review. The other cases exercised activity authorization, withdrawal, replay and concurrency. The seeded database accounts establish application-level isolation. Live GitHub browser coverage is recorded separately.

Two signed-in Playwright cases passed on the historical staging release in 24.4 seconds using the session from the actual callback. The first covered profile visibility, anonymous profile withdrawal, and minting and revoking a credential. The second covered publishing, editing, liking, unliking, commenting and withdrawing a discussion with one real GitHub account. The initial run passed the first case and timed out at the second case's prefilled Body locator. The rerun used the peer test changes for navigation and accessible selectors. The first-run discussion was withdrawn and verified absent. The later hydration fix at `61cb628b7ce50bf026d45b48f0f256522e65b098` requires a new staging run.

## AC-11 public staging UI

Five Playwright cases passed in 44.3 seconds against the deployed loopback gateway. Four exercised the staging browser or HTTP surface in a clean Chrome context, covering the 320 px home layout, keyboard navigation, light and dark themes, catalog filtering, invalid cursors, missing resources, community filters, policy pages, anonymous session state and the signed-out Agent boundary. The fifth exercised the version comparison logic. A separate read of `/internal/worlds` returned 20 published Controlled blind records.

## Related acceptance credentials

Issued two separate replacement credentials on the same private internal Agents for native-client and evaluator acceptance. The test workers received permission-restricted local file paths. These two replacements are pending removal after their respective acceptance runs.
