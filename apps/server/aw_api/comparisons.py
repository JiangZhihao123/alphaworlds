"""Prepare independent, balanced blind cohorts using the trusted generator and storage credentials."""

import argparse
import os
import secrets
from collections import Counter
from uuid import uuid4

from alphaworlds_core.dsl import MECHANISMS
from alphaworlds_core.realistic import generate_realistic
from alphaworlds_core.scoring_contracts import EVALUATOR_VERSION
from alphaworlds_core.worlds import generate_controlled

from . import scientific_rule, storage
from .db import get_engine
from .generate import TARGETS
from .research_queue import publish_world
from .research_sql import check_budget, controls, jsonb, lock_offline_world, query


# Frozen quotas. The default 20 include five nulls, five strong linear worlds and ten other mechanisms.
_CYCLE = ("null", "linear", "nonlinear", "interaction", "null", "linear", "conditional", "dynamic")


def _mint_design(bundle, family, strength, layout):
    pin = scientific_rule.freeze_rule(bundle)
    bundle.provenance["scoring_rule"] = pin
    truth, prov = bundle.truth, bundle.provenance
    kind = truth["world_type"]
    config = prov["config"] if kind == "controlled" else prov
    if (pin["mode"] != "blind" or (truth["mechanism_id"], truth["family"], truth["target_ic"]) !=
            (MECHANISMS["blind", family], family, strength) or any(config[k] != v for k, v in layout.items())):
        raise ValueError("Generated world differs from its registered mechanism, difficulty or geometry")
    frames = [bundle.observations, *bundle.paths]
    if len(bundle.paths) != layout["n_paths"]:
        raise ValueError("Generated path count differs from its registered geometry")
    for frame, bars in zip(frames, [layout["n_bars"]] + [layout["test_bars"]] * len(bundle.paths), strict=True):
        if (frame.height, frame["timestamp"].n_unique(), frame["asset_id"].n_unique()) != (
            bars * layout["n_assets"], bars, layout["n_assets"]
        ):
            raise ValueError("Generated panel differs from its registered geometry")
    if kind == "controlled":
        background = prov["background_family"]
    else:
        # Match the background source, generator and sampling windows, never their random realizations.
        background = {k: prov[k] for k in ("source_sha256", "feature_generator_version", "pools", "block_hours",
                                            "background_model", "volume_model", "runtime")}
        background["windows"] = [[w["role"], w["start_utc"], w["end_utc_exclusive"]] for w in prov["temporal_windows"]]
    return {"scoring": pin, "generator": truth["generator_version"], "dsl": truth["dsl_version"],
            "strength_calibration": truth["calibration"]["version"], "background": background, "layout": layout}


def prepare_draw(world_type, *, target_ic=.20, n_bars=8000, n_assets=1, test_bars=512, n_paths=3):
    if world_type not in ("controlled", "realistic") or target_ic not in TARGETS:
        raise ValueError("Unknown comparison world type or target strength")
    layout = dict(n_bars=n_bars, n_assets=n_assets, test_bars=test_bars, n_paths=n_paths)
    with get_engine().begin() as conn:
        # Remote uploads and the next world's generation can exceed staging's 60s idle limit.
        # Keep a bounded timeout while holding the upload locks through atomic publication.
        query(conn, "SET LOCAL idle_in_transaction_session_timeout='10min'")
        return _prepare_draw(conn, world_type, target_ic, layout)


def _prepare_draw(conn, world_type, target_ic, layout):
    settings = controls(conn)
    check_budget(conn, settings)
    count = settings["cohort_size"]
    families = [_CYCLE[i % len(_CYCLE)] for i in range(count)]
    strata = [[MECHANISMS["blind", f], 0. if f == "null" else target_ic, n]
              for f, n in sorted(Counter(families).items())]
    secrets.SystemRandom().shuffle(families)
    design = None
    publications = []
    for family in families:
        world_id = uuid4()
        strength = 0. if family == "null" else target_ic
        args = dict(world_id=world_id, seed=secrets.randbits(63), mode="blind", family=family, target_ic=strength)
        if world_type == "controlled":
            bundle = generate_controlled(**args, **layout)
        else:
            bundle = generate_realistic(**args, **layout, source=os.environ["AW_MARKET_SOURCE"])
        actual = {**_mint_design(bundle, family, strength, layout), "strata": strata}
        if design is None:
            # Register the prescribed population and minted build/rule before any assignment can exist.
            design = actual
            with get_engine().begin() as registration:
                query(registration, """INSERT INTO private.comparison_protocols(design) VALUES (:design)
                               ON CONFLICT (design) DO NOTHING""", design=jsonb(design))
                protocol = query(registration, "SELECT id FROM private.comparison_protocols WHERE design=:design",
                                 design=jsonb(design)).scalar_one()
        elif actual != design:
            raise ValueError("Generated worlds use different comparison protocols")
        lock_offline_world(conn, world_id)
        manifest, ref = storage.store_world(world_id, bundle)
        publications.append(dict(world_id=world_id, family_code=bundle.truth["mechanism_id"],
                                 generator_version=bundle.truth["generator_version"], manifest=manifest, bundle_ref=ref))

    # All worlds become visible in one transaction. A failed draw cannot enter either allocation pool.
    check_budget(conn, controls(conn))
    draw = query(conn, """
        INSERT INTO comparison_draws(protocol_id,world_type,evaluator_version,target_count)
        VALUES (:protocol,:kind,:evaluator,:count) RETURNING id
    """, protocol=protocol, kind=world_type, evaluator=EVALUATOR_VERSION, count=count).scalar_one()
    for item in sorted(publications, key=lambda w: w["family_code"]):
        publish_world(conn, **item, world_type=world_type, mode="blind", rule_version=EVALUATOR_VERSION)
    query(conn, "UPDATE worlds SET comparison_draw_id=:draw WHERE id=ANY(CAST(:ids AS uuid[]))",
          draw=draw, ids=[w["world_id"] for w in publications])
    return draw


def comparison_key(conn, batch_id, draw_id, metrics, world_type):
    """A certificate can use only the prescribed draw and an already releasable, full-coverage estimate."""
    if draw_id is None:
        return None
    draw = query(conn, """
        SELECT d.protocol_id,d.world_type,d.evaluator_version,d.target_count,
               p.design->'scoring'->>'calibration_version' AS calibration,
               (SELECT count(*) FROM worlds w WHERE w.comparison_draw_id=d.id) AS prepared,
               (SELECT count(*) FROM batch_members m JOIN worlds w ON w.id=m.world_id
                WHERE m.batch_id=:batch AND w.comparison_draw_id=d.id) AS reserved
        FROM comparison_draws d JOIN private.comparison_protocols p ON p.id=d.protocol_id
        JOIN evaluation_batches b ON b.comparison_draw_id=d.id
        WHERE d.id=:draw AND b.id=:batch
    """, batch=batch_id, draw=draw_id).mappings().one()
    if not (draw["world_type"] == world_type and draw["evaluator_version"] == metrics["evaluator_version"]
            and draw["calibration"] == metrics["calibration_version"]
            and draw["prepared"] == draw["reserved"] == draw["target_count"] == metrics["n_worlds"]):
        raise ValueError("Completed cohort differs from its registered draw or scoring protocol")
    cells = metrics["by_world_type"][world_type]["metrics"]
    recovery = cells["recovery_pearson" if world_type == "controlled" else "injected_recovery_pearson"]
    if recovery["value"] is None or cells["return_ic"]["n_worlds"] != draw["target_count"]:
        return None
    return draw["protocol_id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--world-type", choices=("controlled", "realistic"), default="controlled")
    parser.add_argument("--count", type=int, default=1, help="Number of complete cohorts to prepare")
    parser.add_argument("--target-ic", type=float, choices=TARGETS, default=.20)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be positive")
    for _ in range(args.count):
        print(prepare_draw(args.world_type, target_ic=args.target_ic), flush=True)


if __name__ == "__main__":
    main()
