# Background artifact cleanup

The trusted maintenance command compares exact storage keys with a fresh PostgreSQL reference check before deleting each object. Its default preview counts eligible objects. `--apply` deletes them. Keep all submission, scoring and generation writers on the fenced release that includes the calibration digest lock. Use the matching live database and object stores from the same deployment.

| Inventory | Retain |
| --- | --- |
| Predictor `sha256/<digest>.json` | Any submission referencing the digest, including another account's submission |
| Private `reports/<evaluation>/<digest>.json` | Any exact published report reference, or an active evaluation job |
| Observations `assigned/<world>/observations.parquet` and private `worlds/<world>/{index.json,path-N.parquet}` | Active generation jobs, published and retired worlds, or an observation, manifest or private truth reference |
| Private `calibration/<digest>.json` | Any registered scoring rule or comparison protocol referencing the digest |

Queued, running (including expired but unreaped) and retry-wait jobs count as active. The sweep locks the same job row used to finalize, retry or erase the job. Predictors and calibration snapshots use the writer's transaction-scoped digest lock. A busy object is revisited in a later pass. Metadata access, reference checks and deletion use the `aw_migrate` maintenance session. Filesystem traversal uses non-following directory descriptors and unlinks individual regular files only. Unknown layouts, empty directories, temporary upload files, operator files and market data stay outside deletion.

The process must hold the deployment's existing exclusive backup lock from before inventory until completion. The staging wrapper also shares the deployment lock when selecting its image. Offline imports using separate `store_world` and `publish_world` calls must hold the same exclusive backup lock across upload and database commit. The live worker creates its generation job before upload. The matched-draw operator (`aw_api.comparisons`) holds each offline world’s advisory lock from its first upload through the transaction that publishes the entire draw. Cleanup takes that same lock before checking worlds without a generation job. A failed draw releases its locks and leaves its uploaded objects eligible after the grace period. Coordinate restores, snapshots and production cutovers on the same lock. Do not point a restored or candidate database at live stores.

## Enable the timer

From the reviewed checkout, run the following as the deployment operator. Both units use the currently selected environment's image. First deploy that release to all writers.

```sh
install -D -m 0755 infra/ops/cleanup-storage /usr/local/libexec/alphaworlds/cleanup-storage
install -m 0644 infra/ops/systemd/alphaworlds-cleanup@.{service,timer} /etc/systemd/system/
systemctl daemon-reload
```

For staging, use the existing backup lock created by the staging backup job. Grant the container user read access to that empty lock file, keeping the backup directory itself private. The lock must stay on the same inode across backup, erasure and cleanup.

```sh
base=/srv/alphaworlds-staging
install -d -m 0700 -o awstagefiles -g awstagefiles "$base/cleanup"
chgrp awstagefiles "$base/backups/.lock"
chmod 0640 "$base/backups/.lock"
/usr/local/libexec/alphaworlds/cleanup-storage staging
systemctl enable --now alphaworlds-cleanup@staging.timer
```

The service processes at most 64 inventory entries each hour by default. Objects listed as younger than 24 hours are deferred. Preview and apply keep separate cursors in the same private state directory. Each run rotates between the five prefixes. The filesystem mode enumerates sibling names in the selected directories to obtain stable ordering, holding at most one slice per directory in memory. Unknown and fresh entries consume the visit limit too. An interrupted page is safe to repeat. Keep the state directory outside artifact roots. Check `journalctl -u alphaworlds-cleanup@staging.service` for counts or errors. A busy backup defers the run. To pause, stop the timer and let the active service finish.

## Production R2 allocation

Use the production deployment's own backup lock and scheduler host. Give container UID/GID 10001 a persistent private `/srv/alphaworlds-production/cleanup` directory and read access to its empty `backups/.lock` file. Install the overlay next to the production `compose.yml`.

```sh
install -m 0644 infra/ops/cleanup-production.yml /etc/alphaworlds-production/cleanup.yml
```

In root-only `/etc/alphaworlds-production/cleanup-r2.env`, provision the three existing bucket-specific access-key/secret pairs used for writes. Use the API's predictor pair and the worker's observation and private pairs. The overlay inherits the migration database login, production project endpoint and fixed bucket names. The one-shot container receives only the project database socket, backup lock and state volume. The R2 credentials and budget stay out of the application and runner configuration changes.

After checking account-wide headroom for the current billing period, allocate part of it to this cleanup process. Write one line containing the UTC month (`YYYY-MM`) and the **total permitted requests for that month** to root-only `/etc/alphaworlds-production/cleanup-budget`. This is a cumulative ceiling across previews, hourly runs, failed calls and restarts. The counter is committed locally before each list or single-object delete. SDK retries are disabled. Per run, the maximum at the default limit is 69 requests (64 examined keys and up to five lists). R2 continuation tokens are saved after a page completes. No object body is fetched. A budget too small for a list and a potential delete defers the apply pass. The following month requires a new explicit allocation. Usage by other clients and projects must be accounted for separately. Use one state directory on one scheduler host for the account allocation. If the ledger is lost, reconcile actual account usage and the remaining allocation before resuming.

Complete the [production permission checks](objects.md) before activation. Run `/usr/local/libexec/alphaworlds/cleanup-storage production` for a bounded preview, then enable `alphaworlds-cleanup@production.timer` when the operator admits cleanup. The live checks must use the intended production database and buckets. The offline S3 transport test covers request shapes, continuation, failed-request charging and allowance exhaustion. Live R2 behavior and the scheduled deployment require separate verification.

## Verification

On 2026-12-07 all 11 cleanup, account-erasure replay, calibration replay and artifact-store checks passed on a disposable PostgreSQL 16.11 cluster and private external-SSD filesystem. The tests held live submission, report and first-time calibration transactions open during the sweep, paused a real generator and a matched draw after upload but before publication, checked rollback of a failed draw, failed a world upload after its first private path, and resumed the sweep one entry at a time. They checked current report versus abandoned variant, active/retry/terminal jobs, referenced predictors, retired worlds, private calibration pins, symlinks, maintenance login, backup exclusion, independent preview and default grace. The existing full comparison regression also passed across 100 Controlled worlds and five Agent versions, for 12 passing tests in total. Docker Compose 2.39.4 resolved the production overlay with the migration role, three intended mounts, non-root user, read-only root and dropped capabilities. The systemd units were not installed or run. No production service or cloud object was changed.
