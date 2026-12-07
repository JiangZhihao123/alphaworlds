"""Executable, fixed development-fixture study for controlled/1, independent of production seeds."""

import json
import math
from uuid import NAMESPACE_URL, uuid5

import numpy as np
from alphaworlds_core.baselines import pearson
from alphaworlds_core.dsl import FAMILIES
from alphaworlds_core.worlds import generate_controlled
from scipy.stats import binomtest, ttest_1samp


def fixture(mode, cohort, i, family, target, **dimensions):
    key = f"alphaworlds:controlled-study-v1:{mode}:{cohort}:{i}:{family}:{target}"
    return generate_controlled(
        world_id=uuid5(NAMESPACE_URL, key), seed=i, mode=mode, family=family, target_ic=target, **dimensions
    )


def interval(count, total):
    ci = binomtest(count, total).proportion_ci(0.95, method="wilson")
    return {"count": count, "n": total, "ci95": [round(ci.low, 4), round(ci.high, 4)]}


def null_cutoff(scores):
    # Independent training nulls; one-sided finite-sample rank calibration at 5%.
    rank = math.ceil(0.95 * (len(scores) + 1))
    return sorted(scores)[rank - 1]


def test_cutoff_uses_finite_sample_order_statistic():
    assert null_cutoff(list(reversed(range(99)))) == 94


def study(mode):
    def sample_baseline(cohort, index, family="null", target=0.0):
        truth = fixture(mode, cohort, index, family, target).truth
        return truth["baseline"]["score_target_ic"]

    cutoff = null_cutoff([sample_baseline("threshold", i) for i in range(99)])
    fp = sum(sample_baseline("heldout-null", i) > cutoff for i in range(128))
    strong = {}
    for family in FAMILIES[1:]:
        scores = [sample_baseline("strong", i, family, 0.2) for i in range(8)]
        strong[family] = {
            "detected": sum(score > cutoff for score in scores),
            "n": 8,
            "mean_baseline_ic": round(float(np.mean(scores)), 5),
        }
    tiers = {}
    for target in (0.01, 0.03, 0.05, 0.10, 0.20):
        observed = []
        for i in range(20):
            family = FAMILIES[1 + i % 5]
            observed.append(fixture(mode, "tier", i, family, target).truth["oracle_ic"])
        tiers[str(target)] = round(float(np.mean(observed)), 5)

    # Power refers to a privileged oracle directional test at this specific budget.
    # Subtracting the known oracle gives a paired zero-mean background for its size check.
    weak = {}
    for target, n_paths, bars in ((0.01, 32, 4096), (0.03, 16, 1024)):
        detections = background_detections = 0
        for i in range(40):
            family = FAMILIES[1 + i % 5]
            bundle = fixture(mode, "weak-power", i, family, target, n_paths=n_paths, test_bars=bars)
            effect, sham = [], []
            for path in bundle.paths:
                oracle = path["oracle"].to_numpy()
                label = path["target_return"].to_numpy()
                effect.append(pearson(oracle, label))
                sham.append(pearson(oracle, label - oracle))
            detections += int(ttest_1samp(effect, 0, alternative="greater").pvalue < 0.05)
            background_detections += int(ttest_1samp(sham, 0, alternative="greater").pvalue < 0.05)
            del bundle
        weak[str(target)] = {
            "paths": n_paths,
            "bars": bars,
            "oracle_detected": interval(detections, 40),
            "paired_background_detected": interval(background_detections, 40),
        }

    return {
        "calibration_null_n": 99,
        "frozen_baseline_ic_cutoff": round(cutoff, 6),
        "false_positives": interval(fp, 128),
        "strong": strong,
        "mean_hidden_oracle_ic": tiers,
        "weak_power": weak,
    }


if __name__ == "__main__":
    failures = []
    for mode in ("training", "blind"):
        report = study(mode)
        print(json.dumps({mode: report}, indent=2), flush=True)
        if report["false_positives"]["ci95"][0] > 0.05:
            failures.append(f"{mode}: held-out null interval above the 5% target")
        for family, strong in report["strong"].items():
            if strong["mean_baseline_ic"] <= report["frozen_baseline_ic_cutoff"]:
                failures.append(f"{mode}/{family}: mean strong baseline IC below the null cutoff")
        for strength, power in report["weak_power"].items():
            detected = power["oracle_detected"]
            if detected["count"] / detected["n"] < 0.80:
                failures.append(f"{mode}/{strength}: weak oracle power below 80%")
    if failures:
        raise SystemExit("\n".join(failures))
