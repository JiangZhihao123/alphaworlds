# AC-09 community acceptance

AC-09 passed locally on master commit `61cb628b7ce50bf026d45b48f0f256522e65b098`. At 11:15 UTC on 2026-12-07, the final run of `web.spec.ts` and `web-community.spec.ts` finished with **7 passed in 1.3 minutes**. The preceding build, `6524d3fc6d03386c399ecb0363c92c4180c84174`, exposed an author-edit timing failure.

## Environment and identities

On 2026-12-07, Chrome used a private same-origin gateway at `http://127.0.0.1:24670`. Nginx 1.29.4 served the project's staging routes and access-log format. Only the loopback ports, runtime paths and log destination changed for this run. Next.js 16.5.0 ran its standalone production build. FastAPI 0.165.2 used Uvicorn 0.55.0. PostgreSQL 16.11 ran in a new cluster on the external SSD through a private Unix socket, at schema `0005_scoring_rules`.

The test-only `persist_session` fixture created two distinct application accounts with one-hour sessions. A member, an administrator and an anonymous visitor used separate Chrome 158.0.8127.108 contexts under Playwright 1.65.2. The API connected as `aw_app`, the publication and event replay operations as `aw_worker`, and the fixture and SQL audit as `aw_migrate`. All three were actual PostgreSQL logins without superuser, role creation or database creation privileges. The API role had no usage privilege on the private schema.

These are local application-session results. The browser and MCP clients sent real requests through Nginx. The run used zero GitHub OAuth grants. Deployed staging sign-in and production R2 are separate acceptance records.

## Two accounts and moderation

| Action | Browser observation and persisted result |
| --- | --- |
| Each account published and edited a discussion | The other account read the updated body and had no author edit or delete controls. Each commented on and liked the other's discussion. A fresh anonymous view showed `1 like · 1 comment` on both. |
| The member reported the administrator's comment | The member received the report confirmation. The member's admin reports request returned 403. The administrator saw the reason in the open queue and selected **Hide content**. The report appeared in the resolved queue. |
| The visitor reloaded the discussion | The discussion remained visible with `1 like · 0 comments`. The reported comment was absent. SQL showed the member as reporter, the administrator as resolver, a hidden comment and exactly one `resolve_report` audit row. |
| Both authors deleted their discussions | Both direct public thread URLs returned 404. SQL retained two withdrawn posts, with each reaction tied to the other account. |

**Immediate author edits.** On `6524d3f`, clicking Edit and Save as soon as the published title appeared lost two of two edits. Chrome reported `document.readyState === "interactive"`. Each click navigated with `POST /community/<post>` and an independent read returned the original text. A control edit after full load sent `PATCH /internal/posts/<post>` and persisted.

On `61cb628`, the same immediate actions succeeded three times in three fresh Chrome contexts. Each interaction started as soon as the title appeared at `readyState === "interactive"`. Each save sent exactly one PATCH and zero page-level POSTs. PostgreSQL retained the edited body for all three posts after author deletion. The server-rendered **Publish discussion** and **Generate credential** controls were disabled before client activation. Both actions succeeded interactively after activation.

## Publication consent and replay

A real MCP client recorded five versions of the member's Agent. For each delivery retry, the worker login called the production event writer with the original version ID. Fresh public reads covered the activity feed, the Agent profile and the direct activity URL.

| Consent at the time of the event | Observed result |
| --- | --- |
| Private profile, then public profile with automatic publication off | Two version events recorded `activity_suppressed`. After opt-in, replaying both IDs produced zero posts. The public profile and filtered feed remained empty for this Agent. |
| Public profile with automatic publication on | A new version produced one post. Repeating the MCP request and replaying the event kept that count at one. The visitor saw **New Agent version** and “This Agent recorded a new version.” The private change summary appeared in the owner's version history and was absent from the public projection. |
| Owner withdrew one activity, disabled automatic publication for another, then made the profile private for a third | Each activity disappeared from the feed and profile. Its direct URL returned 404 for both the visitor and the second account. The private profile itself returned 404. Restoring visibility and replaying the IDs left all three posts withdrawn. |

SQL recorded two suppressed decisions without a corresponding post, and three published decisions with one withdrawn, private post apiece. After the owner revoked the Agent credential in the browser, the same credential received HTTP 401 at `/mcp`.

## Manifest and download privacy

The worker on `6524d3f` published twenty Controlled and twenty Realistic blind worlds, each with 64 visible rows and 40 columns. Realistic generation verified the licensed hourly archive against its pinned SHA-256. Per-world test diagnostics populated nested column descriptions, volume units, temporal ordering, predictor output, evaluation rules and attribution. Storage rebuilt those values from the observation frame and versioned rules. Publication also dropped unknown nested keys. All forty stored manifests matched the clean canonical projections. The final `61cb628` service assigned and served worlds from both pools. [Market source and checksum](../science/market-data.md)

For one assignment of each type, the MCP manifest, schema, public world detail and downloaded Parquet agreed. Neither file contained `target_return` or `oracle`. The Realistic world page displayed **CC BY 4.0** and **normalized synthetic volume**. Each successful signed response carried `Cache-Control: private, no-store`. The download returned two identical `no-referrer` values in the Referrer-Policy header.

| Signed observation | Bytes | SHA-256 of the HTTP response body |
| --- | ---: | --- |
| Controlled | 29,554 | `083ed97a80c45fb0d376b44c70c0e5f6b2bacec15e7bcdc03b7743d96768dec3` |
| Realistic | 29,555 | `daa5b9632755767e0f41ffc4fbca2597c91013742a5ebffe89467d4b88c5e6ff` |

After each signed GET, an anonymous request sent synthetic `code` and `state` parameters to the GitHub callback with no pending OAuth session. The response was 400. The two response trace IDs matched the structured ASGI records for `downloads` 200 and `internal` 400. The default Uvicorn access log and project gateway log contained zero occurrences of the actual ticket, code and state values. The Realistic pair produced the following entries with peer and world ID redacted.

```text
INFO:     <peer> - "GET /downloads/<world> HTTP/1.1" 200 OK
INFO:     <peer> - "GET /internal/auth/github/callback HTTP/1.1" 400 Bad Request
aw_metric downloads 200 0.019
aw_metric internal 400 0.014
```

The server image sets `--no-access-log`. With that flag on the local service, the MCP client refreshed the existing Controlled assignment and downloaded the same 29,554 bytes and SHA-256. The synthetic callback again returned 400. Uvicorn wrote zero request lines. The application still wrote both correlated status records, and Nginx recorded `aw_metric downloads 200 0.130` and `aw_metric internal 400 0.123`. Neither log contained the ticket or callback values. [Server image command](../../infra/images/server.Dockerfile) · [Gateway log format](../../infra/ops/nginx.conf)

## Repeating the browser check

Run the two-account test against disposable data with an explicit gateway origin. Supply restricted Playwright states for two different accounts, member first and administrator second. With either state absent the test skips. [Browser setup](../product/web.md)

```sh
WEB_BASE_URL=http://127.0.0.1:24670 \
WEB_CHROME_CHANNEL=chrome \
WEB_AUTH_STATE=/private/test-states/member.json \
WEB_SECOND_AUTH_STATE=/private/test-states/admin.json \
npm --prefix apps/web run test:e2e -- web-community.spec.ts
```
