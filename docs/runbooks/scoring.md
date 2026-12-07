# Freeze the controlled discovery rule

The first world minted for an evaluator version, mode and world type binds the whole pool in PostgreSQL. The worker copies the canonical evidence to private content-addressed storage and records its SHA-256, calibration version and generation profile in each immutable world index. At evaluation it verifies the private snapshot, re-fits the registered cutoffs, rechecks the independent audit and verifies the minted profile against the running generator build and numerical environment. Each private report records the actual calibration version. Keep both the private objects and the database in backups.

## Staging

Use the same worker image, CPU architecture and locked Python environment for calibration and generation. Before enqueuing the first controlled blind world under a new evaluator version, run the following in the staging operator shell with `AW_RELEASE` exported to the approved full commit. The existing private mount is writable by the worker. The command requires a new output path and writes 1,024 per-world reference measurements plus a separate audit report.

```sh
docker compose --env-file /etc/alphaworlds-staging/ids.env \
  -f /etc/alphaworlds-staging/compose.yml run --rm --no-deps -e AW_RELEASE worker \
  sh -ec 'umask 077
    set -C
    dir="$AW_PRIVATE_DIR/operator"
    mkdir -p "$dir"
    base="$dir/reference-$AW_RELEASE"
    python -m alphaworlds_core.scoring_reference "$base.json" > "$base.audit.json"
    cat "$base.audit.json"'
```

After verifying `qualified: true` and the registered design in the report, set `AW_CONTROLLED_REFERENCE_FILE=/var/lib/alphaworlds/private/operator/reference-<full-commit>.json` in the worker environment and recreate the worker before requesting the first blind controlled world. A failed audit or incompatible profile prevents minting under the requested empirical rule. An omitted file setting selects continuous scoring when initializing an empty pool. On subsequent mints, an omitted setting reuses the database binding. A conflicting explicit file is rejected. Changes to a pool's selection require a new evaluator version. Stop old workers before applying migration `0005_scoring_rules`. It registers previously published version/mode/type combinations as continuous-only and keeps their original artifacts. Historical evaluations require the worker version named by their assignments.

Blind controlled worlds share the registered geometry (8,000 observed hourly bars, one asset, three independent 512-bar paths). The same rule applies to strict nulls and to every target stratum. Only positive linear IC 0.20 is enrolled for formal discovery. Other positive strata retain signed recovery and return IC. The production generator samples a mixed population. Controlled training and both realistic modes use their continuous protocols. Science reference, smoke and replication UUIDs are reserved from assignment.

## Measured local cost

A complete 1,024-world run on Darwin arm64, Python 3.12.12, NumPy 2.5.5, SciPy 1.18.1 and Polars 1.44.2 took 45.48 s elapsed, 35.14 s user CPU and 1.14 s system CPU with one numerical thread and one Polars thread. Peak RSS was 187,531,264 bytes. The operator input occupied 100,541 bytes and the canonical private snapshot 96,687 bytes shared across the pool. The private audit counted 7/256 null reference exceedances, 12/256 decoy exceedances and 256/256 passes for each positive baseline and oracle under this design. Linux staging requires its own measurements and content ID. The runtime command and these costs cover rule qualification only.
