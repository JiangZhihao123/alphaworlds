import json
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from uuid import UUID

import numpy as np
import polars as pl
import pytest
from alphaworlds_core.baselines import fit_feature_baseline, pearson
from alphaworlds_core.calibration import fit_scale
from alphaworlds_core.dsl import FAMILIES, FEATURE_COLUMNS, evaluate_expression
from alphaworlds_core.worlds import WorldRejected, generate_controlled, validate_controlled
from polars.testing import assert_frame_equal
from scipy.stats import kurtosis

WORLD_ID = UUID("bcb27f6d-d9c5-4ee1-a020-8aa06abe69a2")


def example(**overrides):
    defaults = {
        "world_id": WORLD_ID,
        "seed": 1292735,
        "mode": "training",
        "family": "linear",
        "target_ic": 0.2,
        "n_bars": 180,
        "n_assets": 2,
        "test_bars": 78,
    }
    return generate_controlled(**(defaults | overrides))


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("mode", ["training", "blind"])
def test_six_families_two_domains_real_panel_and_observable_oracle(family, mode):
    target = 0.0 if family == "null" else 0.05
    b = example(mode=mode, family=family, target_ic=target)
    assert len(b.paths) == 3
    assert b.manifest["row_count"] == 360
    assert b.manifest["asset_count"] == 2
    assert b.manifest["world_type"] == "controlled"
    assert b.manifest["frequency"] == "1h" and b.manifest["target_horizon"] == 1
    assert [c["name"] for c in b.manifest["columns"]] == b.observations.columns
    assert len(FEATURE_COLUMNS) >= 30
    assert b.observations.schema["timestamp"] == pl.Datetime("us", "UTC")
    assert b.observations["row_id"].str.contains("^[0-9a-f]{32}$").all()
    assert b.observations["asset_id"].str.contains("^[0-9a-f]{32}$").all()
    assert ("target_return" in b.observations.columns) == (mode == "training")
    assert "oracle" not in b.observations.columns
    assert b.truth["family"] == family and b.truth["has_signal"] == (family != "null")
    assert b.truth["calibration"]["rows"] == 3 * 4096 * 2
    for frame in b.paths:
        assert frame.shape == (78 * 2, 42)
        assert frame["row_id"].n_unique() == frame.height
        close = frame["close"].to_numpy().reshape(78, 2)
        future = frame["target_return"].to_numpy().reshape(78, 2)
        np.testing.assert_allclose(np.log(close[1:] / close[:-1]), future[:-1], atol=2e-14)
        x = {name: frame[name].to_numpy().reshape(78, 2) for name in FEATURE_COLUMNS}
        for t in (0, 4, 42, 77):
            prefix = {name: value[: t + 1] for name, value in x.items()}
            score = evaluate_expression(b.truth["expression"], prefix)[-1]
            oracle = b.truth["coefficient"] * (score - b.truth["center"])
            np.testing.assert_allclose(oracle, frame["oracle"].to_numpy().reshape(78, 2)[t], rtol=0, atol=0)
        if family == "null":
            assert (frame["oracle"] == 0).all()
            assert b.truth["oracle_ic"] is None and b.truth["baseline"]["score_oracle_pearson"] is None
        else:
            assert frame["oracle"].std() > 0 and np.isfinite(b.truth["oracle_ic"])


def parquet_bytes(frame):
    buf = BytesIO()
    frame.write_parquet(buf)
    return buf.getvalue()


def test_private_replay_reproduces_logical_tables_bytes_and_versions():
    original = example(family="dynamic", mode="blind")
    config = original.provenance["config"].copy()
    config["world_id"] = UUID(config["world_id"])
    replay = generate_controlled(**config)
    assert original.provenance == replay.provenance
    assert original.truth == replay.truth and original.manifest == replay.manifest
    for left, right in zip(
        [original.observations, *original.paths], [replay.observations, *replay.paths], strict=True
    ):
        assert_frame_equal(left, right, check_exact=True)
        assert sha256(parquet_bytes(left)).digest() == sha256(parquet_bytes(right)).digest()


def test_controlled_v1_frozen_numeric_fixture():
    b = example(family="dynamic", mode="blind")
    digest = sha256(json.dumps(b.truth["expression"], sort_keys=True).encode())
    for frame in [b.observations, *b.paths]:
        sample = frame.head(16)
        digest.update("".join(sample["row_id"]).encode())
        markets = sample.select("open", "high", "low", "close", "volume", "feature_00", "feature_31")
        digest.update(np.rint(markets.to_numpy() * 1e8).astype("<i8").tobytes())
        if "oracle" in frame.columns:
            targets = sample.select("target_return", "oracle")
            digest.update(np.rint(targets.to_numpy() * 1e12).astype("<i8").tobytes())
    assert digest.hexdigest() == "1594203835e0b859d3eb914aa7d5f1afdaa7c0b790e6bc072b4a774d52d241b1"


@pytest.mark.parametrize("mode", ["training", "blind"])
def test_serialized_parquet_and_manifest_contain_only_public_fields(mode, tmp_path):
    b = example(mode=mode)
    path = tmp_path / "observations.parquet"
    b.observations.write_parquet(path)
    assert path.read_bytes()[:4] == path.read_bytes()[-4:] == b"PAR1"
    assert_frame_equal(pl.read_parquet(path), b.observations, check_exact=True)
    actual = pl.read_parquet_schema(path)
    assert set(actual) == set(b.observations.columns)
    assert set(actual) == {
        "row_id",
        "asset_id",
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume",
        *FEATURE_COLUMNS,
        *(["target_return"] if mode == "training" else []),
    }
    metadata = json.dumps(pl.read_parquet_metadata(path))
    for word in ("seed", "oracle", "coefficient", "expression", "mechanism_id"):
        assert word not in metadata
    public = json.dumps(b.manifest, allow_nan=False)
    for key in (
        "seed",
        "family",
        "mechanism_id",
        "target_ic",
        "coefficient",
        "expression",
        "oracle",
        "private",
    ):
        assert f'"{key}"' not in public
    feedback = json.dumps(b.truth, allow_nan=False)
    for key in ("seed", "row_id", "test_ref", "test_paths", "provenance", "private_key"):
        assert f'"{key}"' not in feedback


def test_split_addresses_are_independent_of_other_path_lengths_and_reveal_no_label_fingerprint():
    small = example(family="conditional", mode="blind")
    large = example(family="conditional", mode="blind", n_bars=240, test_bars=120, n_paths=4)
    assert small.truth["expression"] == large.truth["expression"]
    assert small.truth["coefficient"] == large.truth["coefficient"]
    assert small.truth["calibration"] == large.truth["calibration"]
    assert_frame_equal(
        small.observations, large.observations.head(small.observations.height), check_exact=True
    )
    for a, b in zip(small.paths, large.paths[:3], strict=True):
        assert_frame_equal(a, b.head(a.height), check_exact=True)
    frames = [small.observations, *small.paths]
    ids = [set(frame["row_id"].to_list()) for frame in frames]
    for i, frame in enumerate(frames):
        for j in range(i):
            assert ids[i].isdisjoint(ids[j])
            assert not np.array_equal(
                frame["feature_00"].to_numpy()[:50], frames[j]["feature_00"].to_numpy()[:50]
            )
    null = example(family="null", target_ic=0.0, mode="blind")
    assert null.manifest == small.manifest
    exogenous = ["row_id", "timestamp", "asset_id", *FEATURE_COLUMNS]
    assert_frame_equal(
        null.observations.select(exogenous), small.observations.select(exogenous), check_exact=True
    )
    # Fixed seed and domain give paired innovations across different signal families.
    for a, b in zip(null.paths, small.paths, strict=True):
        np.testing.assert_allclose(
            (b["target_return"] - b["oracle"]).to_numpy(),
            a["target_return"].to_numpy(),
            rtol=1e-12,
            atol=1e-16,
        )
    training = example(family="conditional")
    assert small.provenance["background_family"] != training.provenance["background_family"]
    assert small.truth["mechanism_id"] != training.truth["mechanism_id"]
    assert not small.paths[0].select(FEATURE_COLUMNS).equals(training.paths[0].select(FEATURE_COLUMNS))


@pytest.mark.parametrize(
    "overrides",
    [
        {"world_id": str(WORLD_ID)},
        {"seed": -1},
        {"seed": True},
        {"mode": "other"},
        {"family": "other"},
        {"family": "null", "target_ic": 0.1},
        {"target_ic": 0},
        {"target_ic": float("nan")},
        {"target_ic": 1},
        {"target_ic": True},
        {"n_bars": 2},
        {"n_assets": 0},
        {"n_assets": 5},
        {"n_assets": 1.2},
        {"test_bars": 1},
        {"n_paths": 2},
    ],
)
def test_invalid_configs_are_rejected_before_generation(overrides):
    with pytest.raises(WorldRejected):
        example(**overrides)


def test_quality_gate_rejects_private_leaks_and_inconsistent_data():
    b = example()
    with pytest.raises(WorldRejected, match="public column"):
        validate_controlled(replace(b, observations=b.observations.with_columns(pl.lit(1.0).alias("oracle"))))
    with pytest.raises(WorldRejected, match="manifest"):
        validate_controlled(replace(b, manifest=b.manifest | {"seed": 12}))
    with pytest.raises(WorldRejected, match="truth metadata"):
        validate_controlled(replace(b, truth=b.truth | {"has_signal": False}))
    with pytest.raises(WorldRejected, match="row identifiers"):
        validate_controlled(replace(b, paths=[b.paths[0], b.paths[0], b.paths[2]]))
    corruptions = [
        (pl.concat_str([pl.lit("linear-"), pl.col("row_id")]).alias("row_id"), "opaque ID"),
        (pl.lit(0.0).alias("high"), "OHLCV"),
        (pl.lit(np.nan).alias("volume"), "non-finite"),
        ((pl.col("target_return") + 0.02).alias("target_return"), "next-bar"),
        ((pl.col("oracle") + 0.01).alias("oracle"), "oracle"),
        (pl.lit(None, dtype=pl.Float64).alias("feature_02"), "missing"),
    ]
    for expr, reason in corruptions:
        with pytest.raises(WorldRejected, match=reason):
            validate_controlled(replace(b, paths=[b.paths[0].with_columns(expr), *b.paths[1:]]))


def test_calibration_solves_ic_in_log_return_units():
    s = np.array([-2.0, -2.0, 2.0, 2.0]) + 3
    background = np.array([1.0, -1.0, 1.0, -1.0]) / 100
    for target in (0.01, 0.03, 0.05, 0.1, 0.2):
        scale = fit_scale(s, background, target_ic=target)
        injected = scale.apply(s)
        assert scale.center == 3
        assert pearson(injected, injected + background) == pytest.approx(target)
        assert not np.isclose(scale.coefficient, target)
    with pytest.raises(ValueError, match="nonconstant"):
        fit_scale(np.ones_like(s), background, target_ic=0.2)
    with pytest.raises(ValueError, match="finite"):
        fit_scale(s, background * np.nan, target_ic=0.2)
    with pytest.raises(ValueError, match="degenerate"):
        fit_scale(s, np.zeros_like(s), target_ic=0.2)
    assert (fit_scale(s * 0, background, target_ic=0).apply(s) == 0).all()
    repeated = np.full(17, 0.1)
    assert pearson(repeated, np.arange(17)) is None
    with pytest.raises(ValueError, match="nonconstant"):
        fit_scale(repeated, np.arange(17), target_ic=0.1)


def test_full_size_four_asset_null_has_clustered_volatility_shared_shocks_and_heavy_tails():
    b = example(n_bars=16000, n_assets=4, family="null", target_ic=0)
    returns = b.observations["target_return"].to_numpy().reshape(16000, 4)
    assert kurtosis(returns[:, 0]) > 1
    assert pearson(np.abs(returns[:-1, 0]), np.abs(returns[1:, 0])) > 0.06
    assert pearson(returns[:, 0], returns[:, 1]) > 0.15


def test_baseline_fits_observations_and_scores_without_access_to_labels_or_oracle():
    b = example(n_bars=8000, n_assets=1, family="interaction", test_bars=1024)
    baseline = fit_feature_baseline(b.observations.drop("target_return"))
    assert fit_feature_baseline(b.observations.with_columns(pl.lit(-9.0).alias("target_return"))) == baseline
    path = b.paths[0]
    prediction = baseline.predict(path.drop("target_return", "oracle"))
    np.testing.assert_array_equal(prediction[:75], baseline.predict(path.head(75)))
    assert pearson(prediction, path["oracle"].to_numpy()) > 0.6
    assert b.truth["baseline"]["score_target_ic"] > 0.07
