"""Real PostgreSQL bindings, private objects, generator measurements and sealed worker jobs."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import polars as pl
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import DBAPIError, ProgrammingError

from alphaworlds_core.baselines import fit_feature_baseline
from alphaworlds_core.realistic import generate_realistic
from alphaworlds_core.realistic_market import FILENAME
from alphaworlds_core.scoring import EVALUATOR_VERSION, score_submission
from alphaworlds_core.scoring_contracts import ScoringDataError
from alphaworlds_core.scoring_reference import build_reference_evidence, reference_world_id
from alphaworlds_core.worlds import generate_controlled
from aw_api import research_queue as queue, storage, worker
from aw_api.db import get_engine
from aw_api.research_sql import query
from aw_api.scientific_rule import freeze_rule, score_options
from test_research import ROOT, db, db_role, make_agent, research_db, submit, world


@pytest.fixture(scope="module")
def evidence_file(tmp_path_factory):
    path = os.getenv("AW_TEST_CONTROLLED_REFERENCE_FILE")
    if path:
        return Path(path)
    dest = tmp_path_factory.mktemp("reference") / "measured.json"
    dest.write_bytes(storage.json_bytes(build_reference_evidence()))
    return dest


@pytest.fixture
def rules_db(db, monkeypatch):
    monkeypatch.delenv("AW_CONTROLLED_REFERENCE_FILE", raising=False)
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    # The fixture's owner connection points only at a disposable test database.
    with db.begin() as conn:
        query(conn, "TRUNCATE private.scoring_rules")
    return db


def controlled(**changes):
    args = dict(world_id=UUID("c4ca5455-47b9-4370-be3e-d8044a0de436"), mode="blind",
                seed=85913, family="linear", target_ic=.2)
    return generate_controlled(**(args | changes))


def score(bundle):
    baseline = fit_feature_baseline(bundle.observations)
    scores = [p.select("row_id").with_columns(pl.Series("score", baseline.predict(p))) for p in bundle.paths]
    return score_submission(paths=bundle.paths, scores=scores, world_type=bundle.truth["world_type"],
                            has_target=bundle.truth["has_signal"], decision="found", confidence_alpha=.8,
                            **score_options(bundle.manifest["world_id"], bundle.provenance, bundle.truth))


def test_private_snapshot_replay_and_independent_positive(rules_db, evidence_file, monkeypatch, tmp_path):
    src = tmp_path / "operator.json"
    src.write_bytes(evidence_file.read_bytes())
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", str(src))
    monkeypatch.setenv("AW_PRIVATE_DIR", str(tmp_path / "private"))
    bundle = controlled()
    with ThreadPoolExecutor(max_workers=2) as pool:
        pins = list(pool.map(freeze_rule, (bundle, bundle)))
    assert pins[0] == pins[1]
    bundle.provenance["scoring_rule"] = pin = pins[0]
    manifest, index = storage.store_world(UUID(bundle.manifest["world_id"]), bundle)
    assert "scoring_rule" not in manifest
    assert pin["evidence_sha256"] == storage.digest(storage.json_bytes(json.loads(src.read_bytes())))
    src.unlink()
    saved = storage.read_world(manifest["world_id"], index)
    assert saved.provenance["scoring_rule"] == pin
    options = score_options(manifest["world_id"], saved.provenance, saved.truth)
    assert options["calibration"].qualified and options["calibration"].version == pin["calibration_version"]
    report = score(bundle)
    assert report["calibration_status"] == "calibrated" and report["confirmed_discovery"] is True
    assert report["metrics"]["return_ic"]["value"] > options["calibration"].return_cutoff
    assert report["metrics"]["recovery_pearson"]["value"] > options["calibration"].recovery_cutoff
    with pytest.raises(DBAPIError, match="Cannot discard an immutable empirical pool binding"):
        command.downgrade(Config(str(ROOT / "alembic.ini")), "0004_execution")
    monkeypatch.delenv("AW_CONTROLLED_REFERENCE_FILE")
    weaker = controlled(world_id=uuid4(), target_ic=.03)
    weaker.provenance["scoring_rule"] = freeze_rule(weaker)
    assert weaker.provenance["scoring_rule"] == pin
    weak_report = score(weaker)
    assert weak_report["confirmed_discovery"] is None and weak_report["detectable_target"] is None
    assert weak_report["metrics"]["recovery_pearson"]["value"] is not None
    with pytest.raises(ScoringDataError, match="registered controlled design"):
        freeze_rule(controlled(test_bars=256))
    with pytest.raises(ScoringDataError, match="private world identity"):
        score_options(uuid4(), saved.provenance, saved.truth)
    corrupted = dict(saved.provenance, scoring_rule=pin | {"calibration_version": "different"})
    with pytest.raises(ScoringDataError, match="Minted discovery"):
        score_options(manifest["world_id"], corrupted, saved.truth)
    corrupted = dict(saved.provenance, environment=saved.provenance["environment"] | {"numpy": "different"})
    with pytest.raises(ScoringDataError):
        score_options(manifest["world_id"], corrupted, saved.truth)
    snapshot = tmp_path / "private" / "calibration" / (pin["evidence_sha256"] + ".json")
    snapshot.write_bytes(b"{}")
    with pytest.raises(OSError, match="SHA-256"):
        score_options(manifest["world_id"], saved.provenance, saved.truth)


def test_reject_unregistered_inputs_before_pool_binding(rules_db, evidence_file, tmp_path, monkeypatch):
    bundle = controlled()
    src = tmp_path / "invalid.json"
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", str(src))
    evidence = json.loads(evidence_file.read_bytes())
    audited = next(iter(evidence["audit_null"]))
    canonical = storage.json_bytes(evidence)
    unique_key = f'"{audited}":'.encode()
    src.write_bytes(canonical.replace(unique_key, unique_key + b'0,' + unique_key))
    with pytest.raises(ScoringDataError, match="Duplicate"):
        freeze_rule(bundle)
    for changes in (
        {"audit_null": evidence["audit_null"] | {str(uuid4()): evidence["audit_null"][audited]}},
        {"audit_null": dict.fromkeys(evidence["audit_null"], 1.0)},
        {"positive_stratum": "linear/0.03"},
        {"profile": evidence["profile"].replace("controlled/1", "controlled/unregistered")},
    ):
        src.write_bytes(storage.json_bytes(evidence | changes))
        with pytest.raises(ScoringDataError):
            freeze_rule(bundle)
    for domain in (7041, 7044, 7052):
        with pytest.raises(ScoringDataError, match="reserved reference"):
            freeze_rule(controlled(world_id=reference_world_id(domain, 0)))
    with rules_db.connect() as conn:
        assert query(conn, "SELECT count(*) FROM private.scoring_rules").scalar_one() == 0


def test_continuous_protocol_and_upgrade_compatibility(rules_db, evidence_file, monkeypatch):
    cfg = Config(str(ROOT / "alembic.ini"))
    command.downgrade(cfg, "0004_execution")
    legacy = controlled()
    world_id = UUID(legacy.manifest["world_id"])
    manifest, ref = storage.store_world(world_id, legacy)
    with rules_db.begin() as conn:
        queue.publish_world(conn, world_id=world_id, mode="blind", world_type="controlled",
                            family_code=legacy.truth["mechanism_id"], generator_version=legacy.truth["generator_version"],
                            manifest=manifest, bundle_ref=ref, rule_version=EVALUATOR_VERSION)
    command.upgrade(cfg, "0005_scoring_rules")
    assert score_options(world_id, legacy.provenance, legacy.truth) == {}
    assert score(legacy)["confirmed_discovery"] is None
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", str(evidence_file))
    with pytest.raises(ScoringDataError, match="already frozen"):
        freeze_rule(controlled(world_id=uuid4()))
    train = controlled(mode="training")
    train.provenance["scoring_rule"] = freeze_rule(train)
    assert train.provenance["scoring_rule"]["evidence_sha256"] is None
    assert score(train)["metrics"]["return_ic"]["value"] is not None
    del train.provenance["scoring_rule"]
    with pytest.raises(ScoringDataError, match="Missing minted"):
        score_options(train.manifest["world_id"], train.provenance, train.truth)


def test_worker_private_role_is_append_only(rules_db):
    with rules_db.connect() as conn:
        roles = query(conn, "SELECT rolname FROM pg_roles WHERE rolname IN ('aw_app', 'aw_worker')").all()
    if len(roles) != 2:
        pytest.skip("Create the separate test app and worker roles to check production grants")
    with db_role("aw_worker"):
        assert freeze_rule(controlled())["evidence_sha256"] is None
    for role, statement in (
        ("aw_app", "SELECT * FROM private.scoring_rules"),
        ("aw_worker", "UPDATE private.scoring_rules SET evidence_sha256=NULL"),
        ("aw_worker", "DELETE FROM private.scoring_rules"),
        ("aw_worker", """INSERT INTO private.scoring_rules(evaluator_version,mode,world_type,accepts_legacy)
                         VALUES ('test','blind','controlled',true)"""),
    ):
        with db_role(role), get_engine().begin() as conn, pytest.raises(ProgrammingError):
            query(conn, statement)


def test_realistic_world_keeps_its_injection_metrics(rules_db, monkeypatch):
    archive = Path(os.environ.get("ALPHAWORLDS_MARKET_SOURCE", ROOT / "data" / FILENAME))
    if "ALPHAWORLDS_MARKET_SOURCE" not in os.environ and not archive.is_file():
        pytest.skip("This test uses the licensed archive from scripts/import_market_data.py")
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", "/unused-for-realistic-worlds.json")
    realistic = generate_realistic(world_id=uuid4(), mode="blind", seed=217, family="linear",
                                   target_ic=.2, source=archive, n_bars=128, test_bars=48)
    realistic.provenance["scoring_rule"] = freeze_rule(realistic)
    result = score(realistic)
    assert result["calibration_status"] == "uncalibrated" and result["confirmed_discovery"] is None
    assert result["metrics"]["recovery_pearson"]["value"] is not None


def test_worker_mints_and_scores_one_empirical_mixed_cohort(rules_db, evidence_file, monkeypatch):
    agent, _, _ = make_agent(rules_db)
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", str(evidence_file))
    for seed in (2, 3, 4, 5, 24):  # independently assigned UUIDs, includes strict null and linear IC .20 and .03
        with rules_db.begin() as conn:
            _, job = queue.enqueue_world(conn, "controlled", "blind")
            query(conn, "INSERT INTO private.generation_inputs(job_id,seed) VALUES (:job,:seed)", job=job, seed=seed)
        assert worker.run_one(job_type="generate")
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", "/removed/after-mint.json")
    results = []
    for _ in range(5):
        assigned = world(agent, mode="blind")
        predictor = {"kind": "expression", "expression": {"op": "feature", "name": "feature_00"}}
        ev = submit(agent, assigned, decision="found", predictor=predictor)["evaluation_id"]
        assert worker.run_one(job_type="evaluate")
        with rules_db.connect() as conn:
            results.append(query(conn, "SELECT result FROM private.evaluation_results WHERE evaluation_id=:ev",
                                 ev=ev).scalar_one())
    assert {r["calibration_status"] for r in results} == {"calibrated"}
    assert len({r["calibration_version"] for r in results}) == 1
    assert sum(r["detectable_target"] is True for r in results) == 1
    assert sum(r["detectable_target"] is None for r in results) == 3
    assert sum(r["interpretation"] == "false_positive" for r in results) == 1
    assert all(r["metrics"]["return_ic"]["value"] is not None for r in results)
    with rules_db.connect() as conn:
        assert query(conn, "SELECT status FROM evaluation_batches").scalar_one() == "completed"


def test_matched_stock_binds_actual_empirical_rule_across_concurrent_owners(rules_db, evidence_file, monkeypatch):
    from aw_api.comparisons import prepare_draw
    from aw_api.research import call_tool

    agents = [make_agent(rules_db)[0] for _ in range(2)]
    with rules_db.begin() as conn:
        query(conn, "UPDATE research_controls SET cohort_size=20")
    monkeypatch.setenv("AW_CONTROLLED_REFERENCE_FILE", str(evidence_file))
    with db_role("aw_worker"):
        prepare_draw("controlled")
    monkeypatch.delenv("AW_CONTROLLED_REFERENCE_FILE")
    with db_role("aw_app"), ThreadPoolExecutor(max_workers=2) as pool:
        first = list(pool.map(lambda a: world(a, "blind"), agents))
    with rules_db.connect() as conn:
        members = [set(query(conn, "SELECT world_id FROM batch_members WHERE batch_id=:id",
                             id=a["batch_id"]).scalars()) for a in first]
        assert first[0]["batch_id"] != first[1]["batch_id"]
        assert len(members[0]) == 20 and members[0] == members[1]
    batches = []
    for agent, start in zip(agents, first, strict=True):
        for j in range(20):
            with db_role("aw_app"):
                assigned = start if j == 0 else world(agent, "blind")
                submit(agent, assigned, decision="found", predictor={"kind": "expression", "expression": {
                    "op": "feature", "name": "feature_00"}})
            with db_role("aw_worker"):
                assert worker.run_one(job_type="evaluate")
        batches.append(call_tool(agent, "get_evaluation", {"batch_id": start["batch_id"]}))
    assert batches[0]["comparison_key"] and batches[0]["comparison_key"] == batches[1]["comparison_key"]
    for b in batches:
        assert b["metrics"]["calibration_status"] == "calibrated"
        assert b["metrics"]["calibration_version"].startswith("discovery-evidence-v1-")
        assert b["metrics"]["by_world_type"]["controlled"]["metrics"]["recovery_pearson"]["n_worlds"] == 15
