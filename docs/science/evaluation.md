# Evaluation protocol v0.1

## Public predictor

`numeric-expression-v1` evaluates one frozen numeric JSON tree on the observable
rows of each independent path. Submit it as the `expression` field of a
predictor of kind `expression`. For example, this predictor scores the change
in a factor since the previous observation for the same asset.

```json
{
  "kind": "expression",
  "expression": {
    "op": "sub",
    "args": [
      {"op": "feature", "name": "feature_03"},
      {"op": "lag", "periods": 1, "arg": {"op": "feature", "name": "feature_03"}}
    ]
  }
}
```

| Operator | Required fields besides `op` | Numeric result |
| --- | --- | --- |
| `feature` | `name` | Current observable value. An optional finite literal `fill` replaces a genuine null. |
| `constant` | `value` | Finite literal broadcast to every row. |
| `add`, `sub`, `mul` | `args` containing exactly two trees | Sum, left minus right, or product. |
| `tanh`, `abs`, `square` | `arg` | Pointwise transform. |
| `clip` | `arg`, `min`, `max` | Bound the value between the two inclusive finite limits. |
| `threshold` | `arg`, `value` | 1 when the argument strictly exceeds the finite threshold, otherwise 0. |
| `lag` | `arg`, integer `periods` | Value from that many earlier observations of the same asset. Missing initial history is zero. |

Only published market columns (OHLC, volume, funding_rate, open_interest) and
published `feature_` names with 1–64 ASCII letters, digits or underscores
after the prefix may be referenced. The broker supplies the manifest's
observable columns. Required row keys are `row_id`, `asset_id` and `timestamp`.
The interpreter orders each asset chronologically, computes across whole
paths with causal operators, and restores the input row order. Output is
exactly `row_id` and finite float64 `score`. A nullable feature needs an
explicit `fill` when it contains missing values. NaN, infinity, overflow
at any intermediate step, duplicate row keys and a duplicate asset/bar are
errors.

The tree admits at most 24 nodes, four edges from root to leaf and 48
cumulative lookback bars along any branch. `periods` is at least one. Exact
operator fields and JSON types are checked. Boolean literals are distinct
from numbers. The transport applies the specification's 256 KiB submission
limit before decoding. A fixed interpreter implements the operators without
executing submitted code. Only the trusted scorer reads labels, paired
background returns and oracle values.

## Scores and independent paths

`alpha-evaluator-v0.1.0` compares one submission with frozen hidden paths. The
three decisions are `found`, `not_found` and `insufficient_evidence`. A found
decision requires a predictor. For the other decisions a missing predictor is
valid. Confidence is a finite probability in [0, 1]. The scorer separately
validates each prediction frame against its complete path. Both sides require
unique opaque string row IDs and exactly matching key sets. Each asset has
one observation per timestamp. Paths use distinct row IDs. A malformed
submission raises `InvalidSubmission`. A malformed trusted path or
incompatible calibration raises `ScoringDataError`.

* **Signed recovery** is path Pearson or Spearman correlation against the
  controlled conditional mean or the realistic injected log-return component.
  Pearson measures linear agreement up to a positive affine change. Spearman
  uses averaged ranks for ties. Raw amplitude RMSE is interpretable when both
  vectors use the same units. The independent return IC always uses the
  realized next-bar log return. [SciPy rank convention](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.rankdata.html)
* **Comparison baselines** report the oracle's return IC and a fixed
  one-observation price momentum predictor's return IC and recovery. Momentum
  is log close at t minus log close at the previous bar for that asset, with
  zero at its first observation. Compare these with the submitted predictor on
  the very same paths. The separate calibration run uses an observable model
  fitted to the visible history.
* **Generalization** first gives each asset/bar row equal weight within its
  path, then averages path statistics with equal path weights. A world-level
  metric requires all its paths to define that metric. Constant inputs,
  missing predictions, strict null oracle and absent injections have explicit
  reasons and a JSON null. Valid and total path counts accompany each metric.
  A deterministic 999-draw percentile interval resamples whole independent
  paths using seed 92051, preserving time and cross-asset dependence within
  each draw. A cohort mean resamples entire worlds in the same manner. Fewer
  than three units yields no interval. An interval from three paths can be
  very coarse. Independent agent replications remain the unit for comparing
  agent-learning experiments.
* **Realistic pairs** use the supplied fixed scores on both total and paired
  background returns. If `background_return` is present the scorer verifies
  `target_return = background_return + oracle` within float64 tolerance, then
  reports both ICs and the paired IC difference. This contrast holds scores
  fixed, including when a price-based predictor would change on an entirely
  different price history. An absent pair has an explicit unavailable reason.
  A found declaration without an injection is an `unverified_background_claim`.
  Strict directional false positives are defined exclusively on controlled
  nulls.
* **Simulator** fits one RMS scale to the frozen predictor's visible training
  scores. A missing, zero or unrepresentable scale gives unavailable economics.
  Position at t is clip(score[t] / training_scale, −1, 1). On a balanced panel
  of A assets, each position receives 1/A capital. The next-bar gross simple
  return is the average of position × expm1(target_return). Turnover is the
  average absolute position change across assets and accumulated across bars.
  Opening from flat and final liquidation both incur the 10 bps per-side
  example cost. The simplified simulation charges changes in target positions
  and omits intra-bar drift, borrowing and financing. It reports summed net
  log returns, total turnover, sample net-log-return volatility annualized by
  sqrt(bars_per_year), and maximum fractional drawdown including initial
  equity. The default is 8,760 hourly bars/year. Missing prices, unbalanced
  panels or nonpositive wealth have explicit unavailable reasons. All submitted
  rows still enter the statistical scoring path.

## Detection and disclosure

On a controlled null, every `found` is a false positive, regardless of its
return IC or economic result. Without a qualified rule, formal TPR, precision
and miss rate are unavailable. A qualified positive belongs to a stratum
registered as detectable before its assignment. A confirmed discovery then
requires `found` and both signed, strictly positive empirical evidence gates
below. An abstention, missing score or constant predictor on a qualified
positive counts as a miss. Positive worlds outside the qualified stratum have
unknown detectability and remain in continuous recovery summaries. The TPR
denominator contains detectable positive worlds. The FPR denominator contains
all controlled nulls. Precision divides confirmed discoveries by all found
declarations and is unavailable when any declared positive's eligibility is
unknown.

The private report records `has_target`, `detectable_target` (true, false or
unknown), `confirmed_discovery`, versions, decision, path metrics and sample
sizes. Brier score is (confidence − detectable_target)² on known controlled
labels. A separate private `target_presence_brier` measures agreement with
target presence, including weak targets. Fixed private reliability bins group
eligible controlled worlds into fifths, with probability 1 in the last bin.
Training feedback projects the truth family, expression, signal scaling and
the measured diagnostics after the service authorizes reveal. Its evidence
templates make no assumptions about unrecorded agent experiments.

`aggregate_results` accepts only compatible evaluator, calibration and
annualization versions. It returns one fixed set of world-macro means or
world-level rates per public world type. Each released metric includes its
number of contributing worlds and a 95% interval, rounded to three decimals.
For binomial rates and qualification audits the interval is Wilson's score
interval. [SciPy interval definition](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html)

Counts, estimates and intervals for unsupported cells are all suppressed.
The minimum support is five worlds. A nonempty excluded complement must
also contain at least five. Truth-conditioned results require at least five
positive and five negative worlds. If declarations vary, a binary rate also
requires at least five worlds in each truth-by-found cell. Brier publication
additionally requires a common submitted confidence across the entire public
world type and sufficiently many qualified positives. This prevents
agent-chosen probability weights from encoding individual labels in an exact
mean. Per-world scores, individual probabilities, path data, confidence bins
and diagnostic templates stay private.

For recovery and confirmed discovery the same cell-size guard applies when
some worlds have an absent or constant score on a hidden path. Otherwise
omitting one predictor could make the availability of a metric reveal that
particular world's label.

The service owns assignment uniqueness, mode and finalization of a disjoint
prespecified cohort. Publish the projection once, after the whole cohort
closes. Prefixes, overlapping subsets, arbitrary filters and participant-
selected calibration profiles would make differencing possible. Small-cell
suppression provides no general differential-privacy guarantee against
adversarial predictors or external knowledge.

## Preregistered functional checks

AC-05 uses generated analytical data independent of the world generator. This
protocol fixes the random domains, comparisons and expectations before running
the checks. It measures evaluator correctness. It supplies no calibration for
the production generator or evidence of agent learning.

* For signed recovery, use three paths of 2,048 rows. In each path draw
  independent standard normals X, Z, E and U from NumPy PCG64 using
  `SeedSequence([5105, path_index, stream_index])` (indices start at zero).
  Set M = 0.01 (X + Z) / sqrt(2), and next-bar log return R = M + 0.03 E.
  The oracle, its positive affine rescaling and its reversal have signed
  correlations +1, +1 and −1. The rescaling has nonzero amplitude error.
  tanh(100 M) has perfect rank recovery and imperfect Pearson recovery.
  X recovers 1/sqrt(2) in population, U recovers zero, and the oracle's
  population return IC is 1/sqrt(10). Use absolute tolerance 0.06 on the
  three finite-sample comparisons. A constant score has undefined correlation.
* For a reference operating point, use domains 5106 (63 calibration null
  worlds), 5107 (128 audit null worlds) and 5108 (128 audit positive worlds).
  Each world has three independent paths of 128 rows. Seed X, E and an
  unrelated reference U separately with
  `SeedSequence([domain, world_index, path_index, stream_index])`. Fix the
  directional feature predictor X before drawing data. Null returns are E,
  positive returns are 0.35 X + E. Score each world by its mean path Pearson
  correlation with returns. Lock the one-sided 5% upper order statistic on
  calibration nulls, then count strict exceedances on independent audit worlds.
  Expect an audit null exceedance fraction below 0.20 and a positive reference
  fraction above 0.80. U on the same positives is a negative comparison.
  These broad bounds test a known analytical contrast. Report actual counts
  and binomial intervals. They confer no formal detection threshold on a
  participant submission.

## Frozen discovery calibration design

The opt-in controlled rule uses independent worlds as its sampling unit.
Before obtaining results, register a generator version, population and split,
target stratum, panel geometry, observable baseline, unrelated comparator and
disjoint world IDs/seeds. The return-IC cutoff is the upper order statistic of
the frozen baseline on calibration nulls. The recovery cutoff is the same
statistic of signed Pearson recovery of the unrelated comparator on calibration
positives. With m observations, take order ceil(0.95 (m+1)), clamp the cutoff
at zero and use a strict exceedance. Each fitting split requires at least 100
worlds. Ties make this rule conservative. A zero oracle never enters a
correlation used to learn a cutoff.

On untouched null and positive audits of at least 100 worlds each, require the
upper two-sided 95% Wilson limit to be at most 0.10 for both the null baseline's
return-IC exceedance and the positive decoy's recovery exceedance. Require the
lower limit to be at least 0.80 for both oracle and observable positive
reference passing both evidence gates. These are prespecified qualification
criteria for one design. A failed audit retains its measurements and cannot
activate the rule. Changes to a comparator or design require fresh audit worlds.

The analytical calibration test uses domains 6101–6104 in the order above,
256 worlds per split, three one-asset paths of 128 bars, X as the observable
baseline, U as decoy, and the same positive model 0.35 X + E. Domain 6105
is reserved for evaluation after the rule freezes. This qualification is local
to the analytical design.

The generator qualification run fixes a separate protocol before execution.
Use `controlled/1`, the blind generator mechanics, 8,000 observed hourly bars,
one asset, three 512-bar hidden paths, strict nulls and linear positives with
target IC 0.20. The observable comparator is the generator's frozen
`lag-product-scan/1` fitted exclusively to that world's visible history. The
unrelated comparator is standard Gaussian noise from an independent stream
for each hidden path. Use 256 worlds in each of calibration-null,
calibration-decoy, audit-null and audit-positive, with seed domains 7041 to
7044 in that order. Reference world IDs are UUIDv5 in a dedicated research
namespace. The source module hashes and library versions form part of the
profile. These calibration worlds are private reserved draws, outside every
agent's assignment pool. Domain 7045 is reserved for a subsequent frozen-rule
smoke check. Report the audit even if it fails.

For a post-freeze replication, use domains 7051 (strict null) and 7052
(linear IC 0.20), 256 new worlds each with the same generator, comparators
and path geometry. Apply the existing cutoffs unchanged. Report all four
reference counts and the same Wilson bounds.

### Reproduction and worker integration

Under the project's locked Python 3.12 environment this command builds a new
private JSON file of reference statistics and prints the audit summary.
Source hashes, comparator, environment, design, reference IDs and statistics
determine the calibration version. A fresh run is necessary after a source
or numerical environment change. This evidence is independent of saved agent
submissions.

```sh
PYTHONPATH=packages/alphaworlds-core/src python -m alphaworlds_core.scoring_reference /private/path/new-evidence.json
```

The worker loads a trusted JSON file using
`scoring_reference.load_reference_calibration(evidence)`, which recomputes the
cutoffs, audit outcome and content ID. At world generation, persist the return
value of `controlled_profile(bundle.provenance)` in the private world record.
A stored world needs the original profile or the same immutable generator
build. At assignment, freeze one compatible rule for the whole controlled
cohort, including strict nulls and any unqualified positive strata. At scoring
time supply the rule, private generation profile, opaque world ID and
`f"{family}/{float(target_ic)}"` as the positive signal stratum. The scorer
requires fresh IDs, the matching panel and a qualified audit. An unmatched
design uses the versioned continuous-only protocol. A prospective service
decision must select that protocol before the cohort starts.

The public type-level summaries keep the stable evaluator identifier
`alpha-evaluator-v0.1.0` and separately identify the evidence calibration.
The default is `discovery-evidence-v1-uncalibrated`. The two empirical
cutoffs concern this fixed reference design. They do not estimate the
declaration FPR of arbitrary agents under an arbitrary research strategy.
