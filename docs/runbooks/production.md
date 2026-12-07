# Production configuration and first admission

The production Compose project is `alphaworlds-production`. Use a hostname controlled by the project, the existing host Nginx and a valid certificate for that hostname. The first-install preflight checks DNS ownership and conflicts with existing virtual hosts. Public admission follows the release checks under the operator's deployment authorization.

## Project settings

1. Use the exact reviewed server and web images from the private build. Verify their full revision labels, architecture and recorded image IDs before tagging them locally as `alphaworlds-production-{server,web}:<full-commit>`. Keep the private staging project on its own ports, credentials, storage and Compose name.
2. Supply a dedicated PostgreSQL 17 production instance listening only on the Unix socket directory `/run/alphaworlds-production-pg`, port number 18543. Install and rehearse the dedicated production units per [production recovery](production-recovery.md). In this instance create database `alphaworlds` owned by `aw_migrate` and distinct SCRAM logins `aw_app` and `aw_worker`. Use the existing three-role migration contract and isolated backup/restore procedures. Each service DSN has the form `postgresql+psycopg://ROLE:ENCODED_PASSWORD@/alphaworlds?host=/run/aw-pg&port=18543`. Back up the production DB, private artifacts and immutable evidence to an independent encrypted destination and rehearse restoration before opening ingress. The staging file backup does not capture production R2.
3. Install `infra/compose/production.yml` as `/etc/alphaworlds-production/compose.yml`. Bootstrap creates the three DB role files. Add only missing settings from the examples and create the separate project environment. Preserve the existing database passwords. Set production role files to root:root 0600. Populate them through the authorized secret channel. Set the lowercase approved hostname, full commit and 32-hex R2 account ID in `project.env`. Fill every required credential field before starting the service. The API and worker receive the same derived HTTPS public origin. Register `https://<approved-host>/internal/auth/github/callback` with the dedicated production GitHub OAuth application. Its secret belongs only to the API. Human sign-in, private site routes and Remote MCP at `/mcp` use this single origin.
4. Complete the budget, private-bucket and five bucket-scoped credential checks in [the R2 runbook](objects.md). Install the API pairs in `r2-app.env` and the worker pairs in `r2-worker.env`, both root:root 0600. Production Compose loads each after its matching database environment. Keep the backup and maintenance credentials separate. Only the worker receives the private bucket capability. The web and migrator have no object credentials. Configure CDN bypass for MCP, internal/auth, downloads and authenticated pages. Start with DNS-only and end-to-end trusted TLS. A later proxied DNS change requires independent origin validation and Full (strict) TLS.
5. Place the licensed market file at `/srv/alphaworlds-production/market/pool_hourly_data.parquet`. Generate and verify the release-specific calibration under the pinned worker build per [scoring qualification](scoring.md), then install the approved evidence at the filename selected by `AW_CONTROLLED_REFERENCE_FILE` under the read-only `/run/aw-operator` mount. Production object writes use R2. The `operator` and `market` bind mounts hold only operator-supplied inputs.
6. Qualify a separate compute host using [the runner procedure](sandbox.md), then pin its SSH host, port, host key and measured runtime. Install the restricted SSH key and known_hosts in `/etc/alphaworlds-production/runner`; the container account 10001 must read them, with its private key 0400. The trusted worker has a dedicated egress bridge, no published port and a read-only database socket. It can contact the R2 HTTPS endpoint and the pinned SSH broker. The application host has no predictor execution service. On the compute host the broker invokes the independently qualified gVisor runtime with networking disabled, no R2/DB credentials and no application mounts. Check the production runner's actual isolation and disconnect behavior before admitting submissions.

## DNS and existing Nginx ownership

Once the project controls the exact hostname, generate a fresh challenge with `openssl rand -hex 16`. The authorized DNS operator publishes `_alphaworlds-deploy.<approved-host> TXT "alphaworlds=<challenge>"` and direct A/AAAA records for the project's origin addresses. The challenge proves current DNS write control. Check ownership of any existing project vhost and obtain the hostname's certificate at `/etc/letsencrypt/live/<approved-host>/{fullchain.pem,privkey.pem}`.

Use `/srv/alphaworlds-production/acme` as the Certbot webroot for this hostname. The initial HTTP-only vhost and the final production vhost must both serve `/.well-known/acme-challenge/` from that directory. Verify a public challenge file over plain HTTP before issuance, then remove it. After switching to the final vhost, run `certbot renew --cert-name "$AW_PROD_HOST" --dry-run` and verify the deploy hook reloads Nginx after a successful renewal.

On the server, using the reviewed checkout, run the following with the actual hostname, challenge and **all** approved IP addresses. It only emits the candidate config to standard output.

```sh
sudo infra/production/check-origin "$AW_PROD_HOST" "$DNS_CHALLENGE" "$APPROVED_IPV4" > candidate.conf
```

Add approved IPv6 or additional approved addresses as separate arguments. The check rejects missing/mismatched TXT, mismatched A/AAAA, CNAMEs, incompatible certificate, an occupied project filename and conflicting exact or wildcard names. Regex/dynamic vhost names require separate owner review. It compares the running configuration on disk with the candidate in a private mount namespace and requires Nginx to load the exact new vhost. Pre-existing duplicate-name warnings for unrelated hosts must match by message and count. Any added, missing, or changed warning, a name that can claim the project host, or another diagnostic at warning severity or higher requires review. The check preserves existing symlinks and writes only to its temporary directory. For a subsequent update, inspect the previously approved project-owned file and its history.

## Admission

Use a release window with positive measured CPU, RAM and disk headroom for both the currently running processes and the expected peak. API, trusted worker and web have hard caps of 384, 640 and 224 MiB and 0.50, 0.50 and 0.30 vCPU per project. The migrator is capped at 256 MiB. If the shared host cannot support both stacks and backups, keep production closed pending an approved capacity decision.

For first installation, keep public ingress disabled. On subsequent releases freeze writers and rehearse the schema change and rollback on a quiescent production clone. Retain user data, historical evaluator bindings and object references. After new activity, use a forward repair compatible with the selected database.

```sh
prod=(docker compose --env-file /etc/alphaworlds-production/project.env -f /etc/alphaworlds-production/compose.yml)
"${prod[@]}" --profile '*' config --quiet
"${prod[@]}" --profile ops run --rm --no-deps migrate
"${prod[@]}" up -d --wait api web
"${prod[@]}" exec -T api python - < infra/ops/check-release.py
```

The probe verifies the API's exact schema head, frontend and unauthenticated MCP. It reports old open cohorts and refuses to admit the single configured evaluator with incompatible active jobs. Drain such jobs using their verified matching worker. Idle open cohorts remain recorded. Complete the private R2 positive/denied role tests, independent runner tests and a worker-side generation/evaluation against the production dependencies. For example, feed the reviewed verifier to the actual worker using `"${prod[@]}" --profile worker run --rm --no-deps -T -e AWS_MAX_ATTEMPTS=1 worker python - seed-worker "$SMOKE_UUID" < scripts/verify_r2.py`. Run the app phase with `"${prod[@]}" exec -T -e AWS_MAX_ATTEMPTS=1 api python - app "$SMOKE_UUID" < scripts/verify_r2.py`. Follow the same runbook through the verification and both cleanup phases. Start the persistent queue consumer with `"${prod[@]}" --profile worker up -d --wait worker` after these gates.

Only a separately authorized host operator may install the approved file as `/etc/nginx/sites-enabled/alphaworlds-production.conf`, recheck `nginx -t` and reload the shared Nginx in its change window. Recheck hostname, DNS, live config ownership and other services immediately before cutover. An HTTPS probe resolving the hostname to the chosen origin should validate the publicly trusted TLS chain, home/readiness, MCP authorization and a complete real GitHub login/callback. Verify public DNS and the actual external MCP clients, backup/restore and alerts through the final production origin. A self-signed local rehearsal or a sign-in redirect alone cannot establish these live gates.

## Read promotion traffic

Administrators can read visits, sources, signups and first completed training at [Traffic and first training](https://alphaworlds.org/admin/traffic). On the production host the API container provides the same report in a read-only transaction. Select 1, 7 or 30 UTC calendar dates including today.

```sh
docker exec alphaworlds-production-api-1 python -m aw_api.traffic --days 7
```

Use a fixed channel on each promotion link so the source survives a missing referrer. For r/mcp use `https://alphaworlds.org/?utm_source=reddit_mcp`. For r/ClaudeCode, FinRL and V2EX use `reddit_claudecode`, `finrl` and `v2ex` respectively. Start internal browser checks in a fresh context at `/?utm_source=qa`. QA is excluded from the report.

A pageview is recorded when a visible page runs the site's JavaScript collector. Visitor-days add the daily browser estimates. A returning browser can contribute on multiple dates. Source is the first channel observed that UTC day. At account creation the available channel is recorded once. The conversion rate counts how many accounts registered during the selected period have since completed at least one training evaluation. An empty signup cohort has no conversion rate. The report excludes accounts created before measurement and visits or signups that opted out. Erasing an account removes its signup and training contribution. The anonymous page counts survive erasure.

## Isolated rehearsal, 2026-12-07

A fresh Debian 13 VM ran the production Compose project with a separate PostgreSQL 17 Unix socket, all three DB roles, production R2 settings and non-issued credential fixtures. The existing Nginx configuration tested successfully with the candidate vhost in an isolated mount namespace. An authoritative local DNS fixture supplied TXT/A and empty AAAA. Wrong TXT, unexpected address and an existing matching wildcard vhost were rejected. The enabled directory remained unchanged.

A private TLS test listener routed home and readiness (200), MCP without credentials (401), and actual GitHub sign-in initiation (302) to the product containers. The redirect contained the exact canonical HTTPS callback and set the secure HttpOnly session cookie. The worker's dedicated bridge completed a CA-verified HTTPS connection to a local test endpoint using the configured R2 hostname as TLS SNI. Container checks confirmed the absence of private-bucket configuration on the API and of DB, OAuth and R2 credentials on the web service. Public DNS/TLS, real OAuth exchange, R2 permissions and independent production compute qualification require the approved resources and their live tests.
