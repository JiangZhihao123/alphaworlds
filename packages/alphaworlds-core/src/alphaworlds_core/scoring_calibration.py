"""Fit and independently audit a private, profile-specific controlled discovery rule."""

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass

from .scoring_contracts import EVALUATOR_VERSION, ScoringDataError, finite_number
from .scoring_statistics import binomial_rate


@dataclass(frozen=True)
class PositiveReference:
    baseline_return_ic: float
    baseline_recovery: float
    decoy_recovery: float
    oracle_return_ic: float


@dataclass(frozen=True)
class DiscoveryCalibration:
    """Trusted output of fit_discovery_calibration, never a submission parameter."""

    version: str
    profile: str
    positive_stratum: str
    path_layout: tuple[tuple[int, int], ...]  # (bars, assets) in each balanced path
    return_cutoff: float
    recovery_cutoff: float
    reserved_worlds: frozenset[str]
    fit_counts: tuple[int, int]
    audit_counts: tuple[int, int]
    audit_successes: tuple[int, int, int, int]
    qualified: bool

    def audit_report(self) -> dict:
        n_null, n_positive = self.audit_counts
        null, decoy, baseline, oracle = self.audit_successes
        return {
            "evaluator_version": EVALUATOR_VERSION,
            "calibration_version": self.version,
            "profile": self.profile,
            "positive_stratum": self.positive_stratum,
            "path_layout": [list(pair) for pair in self.path_layout],
            "qualified": self.qualified,
            "return_cutoff": self.return_cutoff,
            "recovery_cutoff": self.recovery_cutoff,
            "n_fit_null": self.fit_counts[0],
            "n_fit_decoy": self.fit_counts[1],
            "null_reference": binomial_rate(null, n_null),
            "positive_decoy": binomial_rate(decoy, n_positive),
            "positive_baseline": binomial_rate(baseline, n_positive),
            "positive_oracle": binomial_rate(oracle, n_positive),
        }

    def passes(self, return_ic: float | None, recovery: float | None) -> bool:
        return (
            return_ic is not None
            and recovery is not None
            and return_ic > self.return_cutoff
            and recovery > self.recovery_cutoff
        )


def fit_discovery_calibration(
    *,
    profile: str,
    positive_stratum: str,
    path_layout: tuple[tuple[int, int], ...],
    calibration_null: Mapping[str, float],
    calibration_decoy: Mapping[str, float],
    audit_null: Mapping[str, float],
    audit_positive: Mapping[str, PositiveReference],
) -> DiscoveryCalibration:
    """Fit the two evidence cutoffs, then qualify on disjoint untouched audits."""
    if (
        not profile
        or not positive_stratum
        or len(path_layout) < 3
        or any(
            type(bars) is not int or bars < 2 or type(assets) is not int or assets < 1
            for bars, assets in path_layout
        )
    ):
        raise ScoringDataError("a named design, stratum and valid path layout are required")
    seen = set()
    for split in (calibration_null, calibration_decoy, audit_null, audit_positive):
        if len(split) < 100 or any(type(key) is not str or not key for key in split):
            raise ScoringDataError("each split requires at least 100 named independent worlds")
        if seen.intersection(split):
            raise ScoringDataError("discovery calibration splits overlap")
        seen.update(split)

    def ic(value: float) -> float:
        value = finite_number(value, "calibration correlation", ScoringDataError)
        if not -1 <= value <= 1:
            raise ScoringDataError("calibration correlations must lie in [-1, 1]")
        return value

    def cutoff(split: Mapping[str, float]) -> float:
        v = sorted(ic(x) for x in split.values())
        return max(0.0, v[math.ceil(0.95 * (1 + len(v))) - 1])

    return_cutoff = cutoff(calibration_null)
    recovery_cutoff = cutoff(calibration_decoy)
    null_success = sum(ic(v) > return_cutoff for v in audit_null.values())
    decoy_success = baseline_success = oracle_success = 0
    positive_records = {}
    for world_id, reference in audit_positive.items():
        baseline_return = ic(reference.baseline_return_ic)
        baseline_recovery = ic(reference.baseline_recovery)
        decoy_recovery = ic(reference.decoy_recovery)
        oracle_return = ic(reference.oracle_return_ic)
        decoy_success += int(decoy_recovery > recovery_cutoff)
        baseline_success += int(baseline_return > return_cutoff and baseline_recovery > recovery_cutoff)
        oracle_success += int(oracle_return > return_cutoff and 1 > recovery_cutoff)
        positive_records[world_id] = [baseline_return, baseline_recovery, decoy_recovery, oracle_return]
    n_null, n_positive = len(audit_null), len(audit_positive)
    qualified = (
        binomial_rate(null_success, n_null)["ci95"][1] <= 0.10
        and binomial_rate(decoy_success, n_positive)["ci95"][1] <= 0.10
        and binomial_rate(baseline_success, n_positive)["ci95"][0] >= 0.80
        and binomial_rate(oracle_success, n_positive)["ci95"][0] >= 0.80
    )
    payload = {
        "protocol": "controlled-evidence-fit-v1",
        "evaluator": EVALUATOR_VERSION,
        "profile": profile,
        "positive_stratum": positive_stratum,
        "path_layout": path_layout,
        "calibration_null": dict(calibration_null),
        "calibration_decoy": dict(calibration_decoy),
        "audit_null": dict(audit_null),
        "audit_positive": positive_records,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    version = "discovery-evidence-v1-" + hashlib.sha256(encoded).hexdigest()
    return DiscoveryCalibration(
        version,
        profile,
        positive_stratum,
        tuple(sorted(path_layout)),
        return_cutoff,
        recovery_cutoff,
        frozenset(seen),
        (len(calibration_null), len(calibration_decoy)),
        (n_null, n_positive),
        (null_success, decoy_success, baseline_success, oracle_success),
        qualified,
    )
