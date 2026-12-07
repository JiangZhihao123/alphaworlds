# Account erasure

## Process one request

The existing Settings endpoint is the user's authorization. It closes their sessions, revokes Agent credentials, hides public contributions and records a pending UUID. Use the environment's existing `aw_migrate` login for the following maintenance actions. The application and worker roles have no erasure grants. All API and worker instances must be on the fenced release before erasure runs. A pre-existing observation link remains usable until its short expiry.

Review pending requests in the intended database before choosing one UUID. Avoid displaying account details in maintenance logs.

```sql
SELECT id, created_at FROM deletion_requests WHERE status='pending' ORDER BY created_at;
```

Give each environment a private (`0700`), durable journal directory backed by encrypted storage independently recoverable from the database and artifact snapshots. The command writes a `0600` record containing the request and account UUIDs, request time, evaluation UUIDs and predictor hashes before any erasure. Mount the journal only in the maintenance process. Keep the independent copy current so an older application checkpoint can be paired with the latest journal.

Set `DATABASE_URL` to the maintenance login and configure the expected predictor and private stores. For files, set `AW_STORAGE=filesystem`, `AW_PREDICTOR_DIR` and `AW_PRIVATE_DIR` to the service's actual writable artifact directories. Run the command with the same exclusive lock that the backup job holds across its database dump and object archive. For example, on the filesystem deployment from the private release checkout:

```sh
PYTHONPATH=apps/server:packages/alphaworlds-core/src \
  flock -x /srv/alphaworlds-staging/backups/.lock \
  python -m aw_api.erase_account "$REQUEST_UUID" --journal "$ERASURE_JOURNAL"
```

The staging Compose `migrate` image can also run this module as a one-off command under the host lock. Mount only the two writable artifact directories and the writable journal into that one-off container, and pass the corresponding container paths.

For R2, provide the existing `AW_STORAGE=r2`, HTTPS `AW_R2_ENDPOINT` and both `AW_R2_PREDICTOR_*` and `AW_R2_PRIVATE_*` bucket settings. Use Object Read & Write on each of those two buckets only. The command enumerates exact evaluation prefixes in the private bucket and deletes individual keys. It submits exact content-addressed deletes in the predictor bucket. Observation credentials are unnecessary. If the deployment has additional replicas, backups, or provider-side retention of deleted objects, include them in the same retention and restore procedure. Qualify list/delete permissions with generated markers before using R2 for account erasure.

`completed` means the scoped files were removed and the relational changes committed. `already_completed` is safe to repeat. A failure during erasure leaves the request pending for a retry. Object removal is idempotent, so some of the inactive account's files may already be gone during a retry. Every live invocation processes one existing request UUID.

Erasure removes browser sessions, credentials, research history and reports, queued and running evaluation jobs, community contributions and related audit records. Remaining operational events lose the erased actor's identity when appropriate. The completed request keeps its UUID, completion status and timestamps. Replies on erased threads are removed with the thread. Other authors' threads, shared worlds and predictors still referenced by submissions remain available. Older report versions from expired worker leases are removed by evaluation prefix. Legacy uploads without database linkage require separate orphan cleanup.

## Restoring a checkpoint

1. Keep the recovered API and workers offline. Restore the database and objects into isolated targets, with no access to the running deployment's buckets or artifact directories. Upgrade the recovered database to the fenced release's schema. Recover the **latest independent** journal, including entries from failed erasure attempts. If the source DB is readable, reconcile its pending deletion requests before cutover using the normal command on the source or on its isolated current copy. A recent request that never reached the journal is subject to the database recovery point when the source is lost.
2. Replay each retained journal entry by its request UUID using the same command and the `--restore` flag against the isolated database and artifact targets. The journal proves the original request existed even if the checkpoint predates it. Where the restored dump lacks an evaluation or predictor present in the backed-up objects, the recorded UUID or hash supplies the missing cleanup scope. The command checks the restored submissions before removing any shared predictor.
3. Verify all replays succeeded and compare their results with the retained journal before reopening the service. If the journal is unavailable or incomplete for the checkpoint, use a checkpoint known to postdate the missing erasures or keep the restored instance offline. Complete the replay checks even when a database restore drill has succeeded.

Keep encrypted database and artifact snapshots on a 14-day schedule, including operator copies. The staging backup job expires VPS copies by the UTC checkpoint ID. The operator's hourly vault job expires the external SSD snapshots and legacy drill copies. Offline media must catch up when reconnected. Within the window, staging keeps its newest two complete checkpoints on the VPS and reclaims older duplicates only after locked verification against the mounted SSD. Confirm expiration in every location, including off-host copies, before discarding any related journal entry. After successful erasure, retain the identifying journal entry until all snapshots that started before the erasure completed have expired. Keep pending or failed entries until the request completes and the relevant snapshots expire. The unlinked request record remains in the database after journal expiration.
