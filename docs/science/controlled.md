# Controlled worlds v1

This internal research note describes the frozen `controlled/1` generator and its L1 functional study. All examples are synthetic development fixtures.

## Generator and artifact contract

`alphaworlds_core.worlds.generate_controlled(*, world_id: UUID, seed: int, mode: str, family: str, target_ic: float, n_bars: int = 8000, n_assets: int = 1, test_bars: int = 512, n_paths: int = 3) -> WorldBundle` takes an externally issued opaque world UUID and a private nonnegative seed. Modes are `training` and `blind`. The six lowercase family names appear below. Null takes IC zero. A positive family takes a finite IC strictly between zero and one. The hourly panel supports one to four assets and at least three independent test paths.

| Bundle field | Contents and destination |
| --- | --- |
| `observations: pl.DataFrame` | The downloadable table. Serialize this field with `bundle.observations.write_parquet(file)`. |
| `paths: list[pl.DataFrame]` | Private independent scoring panels. Each contains observable columns, `target_return` and `oracle`. A trusted broker projects only the observable prefix through the current time before calling a predictor. |
| `truth: dict` | Private explanation. The completed-training reveal may use `schema_version`, `generator_version`, `dsl_version`, `world_type`, `family`, `has_signal`, `mechanism_id`, `expression`, `target_ic`, `center`, `coefficient`, `oracle_definition`, `calibration`, `oracle_ic`, `oracle_ic_reason` and `baseline`. Oracle and baseline diagnostics report path-macro correlations and undefined reasons. Blind access is forbidden. |
| `manifest: dict` | Public `schema_version`, `world_id`, `mode`, `world_type`, `frequency`, `target_horizon` in bars, `row_count`, `asset_count`, `columns`, `temporal_rules`, `predictor_contract` and `evaluation_rules`. Each column has `name`, `dtype`, `unit`, `description`, `nullable` and `available_at`. Storage computes `byte_size` and `sha256` over the actual serialized file before publication. |
| `provenance: dict` | Private generator, DSL and calibration versions, mechanism and background family, RNG algorithm, exact `config` and Python/NumPy/SciPy/Polars versions. Reproduce by restoring `config["world_id"]` to a UUID and passing the config to this version of the generator in the recorded environment. |

Rows sort by `timestamp` then `asset_id`. Identifiers `row_id` and `asset_id` are opaque 32-character lowercase hexadecimal strings. Timestamps are hourly UTC at microsecond precision. All market and research values are complete Float64 columns. The public panel contains `row_id`, `timestamp`, `asset_id`, `open`, `high`, `low`, `close`, `volume`, and `feature_00` through `feature_31`. Training adds the historical label `target_return[t] = log(close[t+1]/close[t])`. The terminal label uses the generated next innovation beyond the file. Blind history still contains previously realized returns through observed closes. Funding and open interest are absent in controlled/1.

## Hidden conditional mean

The innovation is a variance-normalized Student-t mixture of independent common and asset-specific shocks. At each time the volatility scale depends on a persistent log-volatility process and a switching market regime. The innovation has conditional mean zero given the observed history and the volatility. In a positive world the entire directional conditional mean is `oracle = coefficient * (expression - center)`. In null every oracle is exactly zero. Cross-asset and volatility predictability remain present in null.

Returns advance the close by compounding log returns. Each next open equals the preceding close. A bar's wicks use its open, close and independently sampled range shocks. Volume depends on activity regime and the move already realized in that bar. The 32 exogenous candidate factors include persistent drivers, shared shocks and eight noisy proxies. Their assignment to column names varies by world on a stream independent of the choice of signal. No asset-level normalization uses future rows.

`alphaworlds_core.dsl` exports `FEATURE_COLUMNS`, `make_expression(*, family, mode, rng)`, `validate_expression(expression)` and `evaluate_expression(expression, features)`. Features map column names to arrays shaped `(time,)` or `(time, assets)` for one path. The shared `worlds.generate_features(rng, n_bars, n_assets=1)` returns such a mapping with an explicit asset dimension. The shared `calibration.fit_scale(scores, background, *, target_ic)` returns a `SignalScale` with `center`, `coefficient` and `apply(scores)`.

The JSON AST uses `op` and exact operator fields. Feature leaves use `name`, constants use `value`, and non-leaves use an ordered `args` list. Numeric operators are `add`, `mul`, `tanh`, `abs`, `square`, `clip(lower, upper)` and `lag(bars)`. A numeric `threshold(value)` comparison returns a boolean flag. `gate(value, flag)` masks a numeric value. `state_weight(flag, low, high, window)` interpolates between two weights using the observed fraction of true flags in the trailing window. A lag has zero prehistory at the start of each individual path. State frequencies use the available prefix. The validator enforces depth ≤4 edges, ≤24 nodes, and cumulative history ≤48 bars including nested lags and state windows. Finite parameters, registered observables and numeric root type are mandatory.

| Family | Training mechanism | Blind mechanism |
| --- | --- | --- |
| null | Zero mean, geometric regime durations | Zero mean, bounded non-geometric regime durations |
| linear | One or two contemporaneous signed drivers | A distributed lag across one or two drivers |
| nonlinear | Saturation of a signed driver | Signed magnitude or square of a lagged driver |
| interaction | Saturation of a product | Lagged driver times a clipped contemporaneous driver |
| conditional | Level gate on a contemporaneous driver | Magnitude gate on a lagged driver |
| dynamic | Signed coefficient switches with a current observable state | Coefficient evolves with the frequency of a lagged observable state in a trailing window |

The two duration laws also apply to all positive families in their respective domains. Expression shape, support, signs and thresholds are drawn before any formal paths. NumPy PCG64 streams use a fixed SeedSequence address comprising the generator stream version, mode, purpose, path and component. Configuration, calibration, observation and each test path have separate addresses. State, volatility, noise, features, IDs and candles use separate components. Extending a path preserves its prefix. Adding a path preserves existing paths.

## Calibration and rejection

Three independent calibration paths of 4,096 bars estimate expression mean, expression standard deviation and background standard deviation. Under the controlled model the innovation is orthogonal to the observable expression. For target correlation ρ the frozen coefficient is `(background_std / score_std) * ρ / sqrt(1 - ρ²)`. The scale is fixed before generating the observation and test paths. The realized hidden `oracle_ic` is measured separately. Random deviations on short paths are retained. In realistic worlds the known injected component and total historical-background result require separate interpretation.

`validate_controlled(bundle)` checks the in-memory public allowlist, schema, row count, hourly balanced panel, disjoint row IDs, finite values, price bounds, OHLCV relations, close-to-close label alignment and oracle reconstruction from observables. It rejects a constant positive oracle or a nonzero null oracle. Failures raise `WorldRejected` with a reason. Job status, isolated object storage, hashing and the atomic transition to READY belong to the worker. The generator returns only validated bundles. It never selects worlds based on a favorable realized hidden IC.

The frozen baseline, `lag-product-scan/1`, fits only on observable close-to-close returns, excluding the terminal row. It searches level, square and pair-product candidates over the 32 factors at lags zero through four and freezes the most correlated signed candidate. The same fit is possible from a blind public file. Its hidden `score_target_ic` and `score_oracle_pearson` are unweighted means of path-level correlations. A constant input yields JSON null and a reason. These baseline results belong to the private training diagnostics.

## Fixed study design

The development study in `tests/unit/test_world_evidence.py` fixes its cohorts, budgets and decisions before inspecting results. Each cohort uses distinct deterministic fixture UUIDs and independent randomness. Each domain is evaluated separately.

- Fit the observable baseline on 8,000 chronological bars. Freeze its signed candidate before opening the three independent 512-bar test paths. Use the mean of path-level Pearson ICs. Rank 95 of 99 independent null worlds, ascending, fixes the one-sided detection cutoff. Measure false positives on 128 further null worlds per domain. A nominal 5% size is a calibration target. Report counts and Wilson 95% intervals.
- Generate eight independent strong worlds per positive family at target IC 0.20. Record the fraction exceeding the fixed cutoff and mean baseline IC. Check for measurable recovery in all five positive families. Run a separate cohort of 20 worlds at each of 0.01, 0.03, 0.05, 0.10 and 0.20, balanced across the five families. Record mean hidden oracle IC.
- For target IC 0.01 use 32 independent 4,096-bar paths. For 0.03 use 16 independent 1,024-bar paths. At each budget measure power over 40 independent worlds, balanced across families. For each world, apply a one-sided 5% one-sample t test to its independent **path** ICs against zero. Test the same oracle against the paired zero-mean background as a size check. The design target is at least 80% observed power for the privileged oracle. The default three short paths have no such weak-signal power guarantee.

## Measured results

Run on 2026-12-07 with CPython 3.12.12, NumPy 2.5.5, SciPy 1.18.1 and Polars 1.44.2, one synthetic asset per study world. From the repository root, reproduce with `PYTHONPATH=packages/alphaworlds-core/src uv run --frozen python tests/unit/test_world_evidence.py`. The script prints all cohorts, counts and intervals. Fixture UUIDs and seeds are issued by the study and have no connection to production assignments.

The study generated 894 synthetic worlds. Its executable checks flag a held-out null lower confidence bound above 5%, a strong family's mean baseline IC below its null cutoff, or observed weak oracle power below 80%. Separate AC-03 unit checks cover both modes, all six classes, the maximum four-asset panel, frozen fixture replay, prefix causality, rejection of malformed artifacts and exact Parquet round trips. The application's local filesystem storage also wrote and re-read both default-size modes with matching byte counts, SHA-256 and three hidden paths each.

| Domain | Fixed baseline IC cutoff | Held-out null found, Wilson 95% CI | Strong found, target IC 0.20 |
| --- | ---: | --- | --- |
| Training | 0.043789 | 3/128 = 2.34% (0.80%–6.66%) | 40/40, 8/8 in each family |
| Blind | 0.034403 | 9/128 = 7.03% (3.74%–12.82%) | 40/40, 8/8 in each family |

Both intervals contain the 5% design target. They also allow materially different error rates. These two development thresholds apply to this fixed scan and test budget. Formal evaluator thresholds require their own calibration.

| Mean strong baseline IC | Linear | Nonlinear | Interaction | Conditional | Dynamic |
| --- | ---: | ---: | ---: | ---: | ---: |
| Training | 0.17879 | 0.19684 | 0.17741 | 0.14107 | 0.16841 |
| Blind | 0.19290 | 0.19214 | 0.18907 | 0.14358 | 0.12948 |

| Mean realized oracle IC, 20 independent worlds per cell | 0.01 target | 0.03 | 0.05 | 0.10 | 0.20 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Training | 0.00856 | 0.03922 | 0.05981 | 0.10597 | 0.19536 |
| Blind | 0.02447 | 0.03933 | 0.04579 | 0.10196 | 0.20868 |

| Domain | Target IC | Hidden budget per world | Oracle detections, Wilson 95% CI | Paired background detections |
| --- | ---: | ---: | --- | ---: |
| Training | 0.01 | 32 × 4,096 | 39/40 (87.12%–99.56%) | 3/40 |
| Blind | 0.01 | 32 × 4,096 | 38/40 (83.50%–98.62%) | 1/40 |
| Training | 0.03 | 16 × 1,024 | 39/40 (87.12%–99.56%) | 2/40 |
| Blind | 0.03 | 16 × 1,024 | 40/40 (91.24%–100%) | 3/40 |

The enlarged weak-signal budgets exceeded the 80% design target for a predictor with access to the true mechanism. An agent must discover its own predictor. Agent learning and real-market transfer remain unmeasured.
