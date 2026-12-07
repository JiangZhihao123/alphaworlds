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

Two signed-in Playwright cases passed on the historical staging release in 24.4 seconds using the session from the actual callback. The first covered profile visibility, anonymous profile withdrawal, and minting and revoking a credential. The second covered publishing, editing, liking, unliking, commenting and withdrawing a discussion with one real GitHub account. The initial run passed the first case and timed out at the second case's prefilled Body locator. The rerun used the peer test changes for navigation and accessible selectors. The first-run discussion was withdrawn and verified absent.

The hydration regression passed after a fresh real GitHub sign-in on staging `31f2f898caa410bfc50f981c05a815cc446ca518`, schema `0007_blind_archives`. In a fresh Chrome context, Playwright held 16 unmodified Next.js script requests while the server-rendered discussion page loaded. The edit fields and Save button were disabled and clicking Save produced zero navigation POSTs. After script delivery, the real edit returned HTTP 200 (`PATCH`, trace `b3f42828-e97c-4e7b-9991-6b502992053e`) and the edited body persisted after reload. The disposable discussion was withdrawn and verified absent.

## AC-11 public staging UI

Five Playwright cases passed in 44.3 seconds against the deployed loopback gateway. Four exercised the staging browser or HTTP surface in a clean Chrome context, covering the 320 px home layout, keyboard navigation, light and dark themes, catalog filtering, invalid cursors, missing resources, community filters, policy pages, anonymous session state and the signed-out Agent boundary. The fifth exercised the version comparison logic. A separate read of `/internal/worlds` returned 20 published Controlled blind records.

## Related acceptance credentials

Issued two separate replacement credentials on the same private internal Agents for staging acceptance. Both native clients completed their first-release runs. During the `0007_blind_archives` release, the sandbox worker and external black-box researcher received distinct retained credentials via permission-restricted local file paths. After both tasks confirmed that their writes had drained, both credentials were revoked through the staging browser. The gateway rejected both with HTTP `401`, traces `9b7385ee-800c-45eb-9821-2f7e77a655a7` and `fe606790-370d-4d90-9df3-4790c88388ec`. The fresh browser session was also signed out. The old cookie returned `401` for `/internal/agents`, trace `820ad102-e1d9-4184-b59b-99521788acd6`. The local retained credential files and scoped browser state were removed.

## Production AC-01

On 2026-12-07 (UTC), the GitHub settings page for the dedicated `AlphaWorlds Production` OAuth app showed homepage `https://alphaworlds.org` and exact redirect URI `https://alphaworlds.org/internal/auth/github/callback`. The staging registration was kept separate. [Production app settings](https://github.com/settings/applications/4091825)

Public recursive DNS returned the approved production address. At that address, the canonical HTTPS readiness probe verified the certificate and hostname and returned HTTP `200`. The production OAuth start endpoint returned HTTP `503` before credentials were installed.

GitHub required the owner to complete **Confirm access** before generating the client secret. Production credential installation, the live GitHub callback, production Agent credential tests, sign-out and the training-only native client handoff are pending that verification.
