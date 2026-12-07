"""Reproduce the preregistered controlled-generator reference calibration."""

import argparse
import hashlib
import json
import platform
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import numpy as np

from .scoring_calibration import (
    DiscoveryCalibration,
    PositiveReference,
    fit_discovery_calibration,
)
from .scoring_statistics import correlation, macro

POSITIVE_STRATUM = "linear/0.2"
_SPLITS = ("calibration_null", "calibration_decoy", "audit_null", "audit_positive")


@lru_cache(maxsize=1)
def _source_digest() -> str:
    from . import baselines, calibration, dsl, worlds

    digest = hashlib.sha256()
    for module in (baselines, calibration, dsl, worlds):
        digest.update(Path(module.__file__).read_bytes())
    return digest.hexdigest()


def controlled_profile(provenance: dict) -> str:
    """Capture this design at generation time, in the same immutable generator build."""
    config = provenance["config"]
    design = {
        "generator": provenance["generator_version"],
        "dsl": provenance["dsl_version"],
        "scale": provenance["calibration_version"],
        "source_sha256": _source_digest(),
        "environment": provenance["environment"],
        "os": platform.system(),
        "architecture": platform.machine(),
        "baseline": "lag-product-scan/1",
        **{k: config[k] for k in ("mode", "n_bars", "test_bars", "n_assets", "n_paths")},
    }
    return json.dumps(design, separators=(",", ":"), sort_keys=True)


def reference_world_id(domain: int, index: int) -> UUID:
    """Opaque ID reserved by the preregistered reference or replication draw."""
    tag = f"urn:alphaworlds:research:controlled-linear20-v1:{domain}:{index}"
    return uuid5(NAMESPACE_URL, tag)


def reference_world(domain: int, index: int, family: str):
    from .worlds import generate_controlled

    world_id = reference_world_id(domain, index)
    seed = int(np.random.SeedSequence([domain, index, 0]).generate_state(1, dtype=np.uint64)[0])
    bundle = generate_controlled(
        world_id=world_id,
        seed=seed,
        mode="blind",
        family=family,
        target_ic=0.0 if family == "null" else 0.2,
        n_bars=8000,
        n_assets=1,
        test_bars=512,
        n_paths=3,
    )
    return str(world_id), bundle


def reference_comparison(
    domain: int, index: int, *, positive: bool
) -> tuple[str, str, float | PositiveReference]:
    """Score both comparators with the evaluator's signed correlation and path macro."""
    from .baselines import FeatureBaseline

    world_id, bundle = reference_world(domain, index, "linear" if positive else "null")
    profile = controlled_profile(bundle.provenance)
    baseline = FeatureBaseline(**bundle.truth["baseline"]["candidate"])
    scores = [baseline.predict(p) for p in bundle.paths]

    def ic(vectors, col):
        per_path = [correlation(x, p[col].to_numpy()) for x, p in zip(vectors, bundle.paths, strict=True)]
        return macro(per_path, unit="paths", require_complete=True)["value"]

    baseline_ic = ic(scores, "target_return")
    if not positive:
        return world_id, profile, baseline_ic
    noise = [
        np.random.default_rng(np.random.SeedSequence([domain, index, i + 1])).standard_normal(p.height)
        for i, p in enumerate(bundle.paths)
    ]
    oracle = [p["oracle"].to_numpy() for p in bundle.paths]
    return (
        world_id,
        profile,
        PositiveReference(
            baseline_ic, ic(scores, "oracle"), ic(noise, "oracle"), ic(oracle, "target_return")
        ),
    )


def build_reference_evidence() -> dict:
    from .baselines import BASELINE_VERSION
    from .worlds import GENERATOR_VERSION

    if (GENERATOR_VERSION, BASELINE_VERSION) != ("controlled/1", "lag-product-scan/1"):
        raise ValueError("the reference recipe requires the preregistered generator and comparator")
    evidence = {"positive_stratum": POSITIVE_STRATUM, "path_layout": [[512, 1]] * 3}
    for domain, split in enumerate(_SPLITS, start=7041):
        records = {}
        is_null = split.endswith("null")
        for index in range(256):
            world_id, profile, measurement = reference_comparison(domain, index, positive=not is_null)
            if "profile" not in evidence:
                evidence["profile"] = profile
            if is_null:
                records[world_id] = measurement
            elif split == "calibration_decoy":
                records[world_id] = measurement.decoy_recovery
            else:
                records[world_id] = asdict(measurement)
        evidence[split] = records
    return evidence


def load_reference_calibration(evidence: dict) -> DiscoveryCalibration:
    """Recalculate cutoffs, independent audit and content ID from private evidence."""
    return fit_discovery_calibration(
        profile=evidence["profile"],
        positive_stratum=evidence["positive_stratum"],
        path_layout=tuple(tuple(pair) for pair in evidence["path_layout"]),
        calibration_null=evidence["calibration_null"],
        calibration_decoy=evidence["calibration_decoy"],
        audit_null=evidence["audit_null"],
        audit_positive={k: PositiveReference(**v) for k, v in evidence["audit_positive"].items()},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private_output", type=Path, help="new private reference evidence JSON file")
    args = parser.parse_args()
    if args.private_output.exists():
        parser.error("output already exists")
    evidence = build_reference_evidence()
    rule = load_reference_calibration(evidence)
    with args.private_output.open("x", encoding="utf-8") as output:
        json.dump(evidence, output, sort_keys=True, allow_nan=False)
    print(json.dumps(rule.audit_report(), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
