# Private production R2 storage

## Provisioning status

The three private Standard buckets and five service credentials passed the live checks on 2026-12-07. On us-2 the API and worker R2 environments are stored separately in `/etc/alphaworlds-production/r2-app.env` and `r2-worker.env`. The independent recovery credential in `backup-r2.env` has Object Read Only for exactly these three buckets. All three files are owned by root with mode 0600.

Recheck the current account-wide Standard storage, Class A and Class B totals and the bucket count before further provisioning. See the [acceptance record](../acceptance/r2.md), [Cloudflare Billable Usage](https://dash.cloudflare.com/?to=/:account/billing/billable-usage) and [R2 Overview](https://dash.cloudflare.com/?to=/:account/r2/overview).

## Buckets

Standard includes 10 GB-month, 1 million Class A requests and 10 million Class B requests per month. The account includes 100,000 buckets across storage classes. Both listing buckets and creating them are Class A operations. Before provisioning or writing a marker, allow for other projects' concurrent usage, the reporting delay, three additional buckets, three sub-KiB objects and the check requests. A zero-dollar invoice alone does not establish remaining headroom. Stop if available headroom cannot cover the work. [R2 pricing](https://developers.cloudflare.com/r2/pricing/) · [Billing periods and usage](https://developers.cloudflare.com/billing/manage/billable-usage/)

In the verified Wrangler account, create each **missing** bucket once. Check existing project buckets separately if resuming. Use the default jurisdiction and the western North America placement hint. Run from a directory without a Workers project configuration. Check both public access paths for each bucket.

```sh
for bucket in alphaworlds-prod-observations alphaworlds-prod-predictors alphaworlds-prod-private
do
  wrangler r2 bucket create "$bucket" --storage-class Standard --location wnam || break
done
```

For each bucket, run `wrangler r2 bucket dev-url get "$bucket"` and `wrangler r2 bucket domain list "$bucket"`. Require disabled public access and zero connected custom domains before issuing credentials or writing objects. Record those two results per bucket. Keep raw CLI output local. Leave the buckets without public routes, CDN or Worker bindings. [R2 public access controls](https://developers.cloudflare.com/r2/buckets/public-buckets/)

## Five bucket-scoped credentials

Under **R2 → Manage API Tokens**, an authorized operator selects **Create Account API token**, an **Object** permission and **Apply to specific buckets only**. Issue one token for each row. The worker handles both generation and scoring. Its configuration must be separate from the application even where the variable names match. [Manage R2 API tokens](https://dash.cloudflare.com/?to=/:account/r2/api-tokens) · [Cloudflare permissions](https://developers.cloudflare.com/r2/api/tokens/)

| Process | Variable prefix | Single bucket | R2 permission | Use |
| --- | --- | --- | --- | --- |
| API / MCP | `AW_R2_OBSERVATION` | `alphaworlds-prod-observations` | Object Read only | Sign GET for an authorized assignment |
| API / MCP | `AW_R2_PREDICTOR` | `alphaworlds-prod-predictors` | Object Read & Write | Save submissions and verify their SHA-256 by reading back |
| Trusted worker | `AW_R2_OBSERVATION` | `alphaworlds-prod-observations` | Object Read & Write | Publish and read observations |
| Trusted worker | `AW_R2_PREDICTOR` | `alphaworlds-prod-predictors` | Object Read only | Retrieve and verify submitted predictors |
| Trusted worker | `AW_R2_PRIVATE` | `alphaworlds-prod-private` | Object Read & Write | Publish and verify test paths, truth and scoring reports |

Inject `AW_ENV=production`, `AW_STORAGE=r2` and `AW_R2_ENDPOINT` (the account's HTTPS S3 API endpoint from R2 Overview) into each trusted service. For each authorized row set `<prefix>_BUCKET`, `<prefix>_ACCESS_KEY_ID` and `<prefix>_SECRET_ACCESS_KEY` in that process's own secret environment. Capture the secret directly into the deployment secret store when Cloudflare displays it. Keep the private prefix entirely absent from the API. The web frontend, external runner and user predictor receive zero R2 credentials. User code receives only the current allowed observations through the broker and no database credentials.

MCP assignment authorization precedes issuing the 900-second GET. Only hand the signed URL to the authorized receiver. Filter the entire URL from traces, tool-call logs, HTTP debug logs and error reports. For credential rotation, issue a same-scope replacement, update only the owning process, restart it to clear the cached boto3 client, verify access, then revoke the old token. In a disclosure, revoke the affected credential immediately and reissue authorized downloads after replacement. [Presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)

**Temporary operator access.** With an already authorized project R2 parent token, the official Temporary Credentials API can issue a short-lived credential for one bucket, an object permission and optional exact objects or prefixes. The derived credential cannot exceed the parent's authority. Keep the parent with the trusted issuer. An operator-side S3 client must supply the returned access key ID, secret access key **and session token**, including for presigning. The current application supplies only the two long-lived S3 fields, so temporary credentials require session-token support and expiry handling before use there. No authorized project parent token was available for this check. [Cloudflare temporary credentials](https://developers.cloudflare.com/r2/api/s3/temporary-credentials/)

## Live proof

After the usage and visibility checks, run the commands from the repository root in fresh processes with the indicated role's production secret environment. Use the locked project Python and export `PYTHONPATH=apps/server` and `AWS_MAX_ATTEMPTS=1` to bound the check's requests. One successful run issues three marker writes, twelve conditional write denial checks, up to 24 reads (including negative checks and cleanup) and three deletes. Provisioning and visibility checks are additional. Generate one fresh UUID with `python -c 'import uuid; print(uuid.uuid4())'` and set `SMOKE_UUID` to that same non-secret value in both sessions. Keep SDK and HTTP debug logging off.

```sh
# Trusted worker environment
python scripts/verify_r2.py seed-worker "$SMOKE_UUID"
# API environment
python scripts/verify_r2.py app "$SMOKE_UUID"
# Trusted worker environment
python scripts/verify_r2.py worker "$SMOKE_UUID"
```

The worker seeds disposable observation and private markers under keys derived from the smoke UUID. The API must download the signed observation with matching bytes and a no-store cache policy, see the unsigned request denied, and save a uniquely hashed predictor. The worker must read that predictor. An unsigned GET must yield an S3 authorization error: HTTP 403 with code `AccessDenied`, or HTTP 400 with code `InvalidArgument` and message exactly `Authorization`, as observed at the default R2 S3 endpoint. Each of the five credentials must receive S3 `403 AccessDenied` when reading or attempting a conditional write to each of the other buckets’ existing markers. Both read-only credentials must receive the same denial on a conditional write to their own marker. A missing object, bad signature, timeout or precondition failure fails the check. The procedure never executes a predictor or registers a world in the database.

Run both cleanup phases even after a partial failure, using the **same** UUID. Cleanup verifies marker contents before deletion and checks for absence afterward.

```sh
# API environment
python scripts/verify_r2.py clean-app "$SMOKE_UUID"
# Trusted worker environment
python scripts/verify_r2.py clean-worker "$SMOKE_UUID"
```

Record the timestamp, Git revision, role, phase outcome and cleanup result. If a denial fails, revoke the affected permission and recheck before enabling production storage. Live acceptance requires all five phases and the bucket visibility evidence.
