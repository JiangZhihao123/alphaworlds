"""Bind trusted discovery evidence to a pool before its first world can be published."""

import json
import os
import platform
from functools import lru_cache
from pathlib import Path

import numpy as np
import polars as pl
import scipy
from alphaworlds_core.scoring_calibration import DiscoveryCalibration
from alphaworlds_core.scoring_contracts import EVALUATOR_VERSION, ScoringDataError
from alphaworlds_core.scoring_reference import (
    POSITIVE_STRATUM, controlled_profile, load_reference_calibration, reference_world_id,
)
from alphaworlds_core.scoring_statistics import CALIBRATION_VERSION

from . import storage
from .db import get_engine
from .research_sql import lock_artifact_digest, query


@lru_cache(maxsize=None)
def _reference_ids(domain: int) -> frozenset[str]:
    return frozenset(str(reference_world_id(domain, i)) for i in range(256))


_SPLITS = {"calibration_null": 7041, "calibration_decoy": 7042, "audit_null": 7043, "audit_positive": 7044}


def _world(world_id, provenance, truth):
    kind = truth["world_type"]
    config = provenance["config"] if kind == "controlled" else provenance
    if (kind not in ("controlled", "realistic") or config["mode"] not in ("blind", "training")
            or config["world_id"] != str(world_id) or config["family"] != truth["family"]
            or config["target_ic"] != truth["target_ic"] or truth["has_signal"] != (truth["family"] != "null")
            or provenance["generator_version"] != truth["generator_version"]):
        raise ScoringDataError("Inconsistent private world identity, generation design or target stratum")
    if any(str(world_id) in _reference_ids(d) for d in (*_SPLITS.values(), 7045, 7051, 7052)):
        raise ScoringDataError("A reserved reference world cannot enter the assignment pool")
    return {"evaluator": EVALUATOR_VERSION, "mode": config["mode"], "kind": kind}


def _qualified(evidence: dict, provenance: dict, profile: str) -> DiscoveryCalibration:
    config = provenance["config"]
    if not isinstance(evidence, dict) or set(evidence) != {*_SPLITS, "profile", "positive_stratum", "path_layout"}:
        raise ScoringDataError("Invalid registered reference document")
    if (evidence["profile"] != profile or evidence["positive_stratum"] != POSITIVE_STRATUM
            or evidence["path_layout"] != [[512, 1]] * 3
            or (config["mode"], config["n_bars"], config["n_paths"], config["test_bars"], config["n_assets"])
            != ("blind", 8000, 3, 512, 1)):
        raise ScoringDataError("Reference evidence does not match the registered controlled design")
    runtime = {"python": platform.python_version(), "numpy": np.__version__,
               "scipy": scipy.__version__, "polars": pl.__version__}
    if provenance["environment"] != runtime:
        raise ScoringDataError("Numerical environment differs from the minted world")
    if any(evidence[split].keys() != _reference_ids(domain) for split, domain in _SPLITS.items()):
        raise ScoringDataError("Reference world IDs differ from the preregistered independent splits")
    rule = load_reference_calibration(evidence)
    if not rule.qualified:
        raise ScoringDataError("Independent reference audit did not qualify this rule")
    return rule


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ScoringDataError("Duplicate reference field or world ID")
    return fields


def _binding(conn, pool):
    return query(conn, """
        SELECT evidence_sha256, accepts_legacy FROM private.scoring_rules
        WHERE evaluator_version=:evaluator AND mode=:mode AND world_type=:kind
    """, **pool).mappings().one_or_none()


def _metadata(pool, profile, ref, rule):
    return {"evaluator_version": pool["evaluator"], "mode": pool["mode"], "world_type": pool["kind"],
            "profile": profile, "evidence_sha256": ref,
            "calibration_version": rule.version if rule else CALIBRATION_VERSION}


def freeze_rule(bundle) -> dict:
    """Return the metadata for bundle.provenance['scoring_rule'] before immutable storage."""
    manifest, provenance = bundle.manifest, bundle.provenance
    pool = _world(manifest["world_id"], provenance, bundle.truth)
    if (manifest["world_type"], manifest["mode"]) != (pool["kind"], pool["mode"]):
        raise ScoringDataError("World manifest and private pool disagree")
    profile = controlled_profile(provenance) if pool["kind"] == "controlled" else None
    source = None
    if pool["kind"] == "controlled" and pool["mode"] == "blind":
        source = os.getenv("AW_CONTROLLED_REFERENCE_FILE")
    evidence = json.loads(Path(source).read_bytes(), object_pairs_hook=_unique_fields) if source else None
    requested = storage.digest(storage.json_bytes(evidence)) if source else None
    with get_engine().begin() as conn:
        binding = _binding(conn, pool)
        if binding is None:
            if source:
                _qualified(evidence, provenance, profile)
                lock_artifact_digest(conn, requested)
                if storage.save_calibration(evidence) != requested:
                    raise ScoringDataError("Private snapshot did not preserve the canonical evidence digest")
            query(conn, """
                INSERT INTO private.scoring_rules (evaluator_version, mode, world_type, evidence_sha256)
                VALUES (:evaluator, :mode, :kind, :ref) ON CONFLICT DO NOTHING
            """, **pool, ref=requested)
            binding = _binding(conn, pool)
        ref = binding["evidence_sha256"]
        if source and requested != ref:
            raise ScoringDataError("A different discovery protocol is already frozen for this pool")
        rule = _qualified(storage.load_calibration(ref), provenance, profile) if ref else None
    return _metadata(pool, profile, ref, rule)


def score_options(world_id, provenance: dict, truth: dict) -> dict:
    """Verify the mint and return scorer kwargs. An operator file is never read at evaluation."""
    pool = _world(world_id, provenance, truth)
    with get_engine().connect() as conn:
        binding = _binding(conn, pool)
    if binding is None:
        raise ScoringDataError("No scoring protocol bound to this evaluation pool")
    if "scoring_rule" not in provenance and binding["accepts_legacy"]:
        # The migration explicitly registered these pre-binding worlds as continuous-only.
        return {}
    pin = provenance.get("scoring_rule")
    if not isinstance(pin, dict):
        raise ScoringDataError("Missing minted discovery protocol")
    ref = binding["evidence_sha256"]
    profile = controlled_profile(provenance) if pool["kind"] == "controlled" else None
    rule = _qualified(storage.load_calibration(ref), provenance, profile) if ref else None
    if pin != _metadata(pool, profile, ref, rule):
        raise ScoringDataError("Minted discovery protocol differs from the frozen pool or build")
    if rule is None:
        return {}
    return {"world_id": str(world_id), "calibration": rule, "calibration_profile": profile,
            "signal_stratum": f"{truth['family']}/{float(truth['target_ic'])}"}
