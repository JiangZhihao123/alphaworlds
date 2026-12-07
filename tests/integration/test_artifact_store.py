import hashlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aw_api import storage


@pytest.fixture
def filesystem(tmp_path, monkeypatch):
    monkeypatch.setenv("AW_STORAGE", "filesystem")
    monkeypatch.setenv("AW_ENV", "test")
    for kind in ("PREDICTOR", "OBSERVATION", "PRIVATE"):
        monkeypatch.setenv(f"AW_{kind}_DIR", str(tmp_path / kind))
    monkeypatch.setenv("AW_DOWNLOAD_SECRET", "test-only-signing-key-" * 3)
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://testserver")
    return tmp_path


def packet(wid):
    public = pl.DataFrame({"row_id": ["first"], "asset_id": ["asset"],
                           "timestamp": [100], "feature_00": [0.4]})
    hidden = public.with_columns(pl.lit(1.).alias("target_return"), pl.lit(.5).alias("oracle"),
                                 pl.lit(3.).alias("background_return"))
    return SimpleNamespace(observations=public, paths=[hidden] * 3,
                           manifest={"world_id": str(wid), "mode": "blind", "seed": 1234},
                           truth={"family": "test"}, provenance={"seed": 1234})


def test_signed_download_is_one_observation_only(filesystem):
    wid = uuid4()
    bundle = packet(wid)
    manifest, ref = storage.store_world(wid, bundle)
    stored = storage.read_world(wid, ref)
    assert "seed" not in manifest and stored.truth == bundle.truth
    assert storage.predictor_inputs(stored.paths[0]).columns == bundle.observations.columns
    app = FastAPI()
    app.include_router(storage.router)
    client = TestClient(app)
    url, expiry = storage.sign_observation(wid)
    signed = urlsplit(url)
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert hashlib.sha256(response.content).hexdigest() == manifest["sha256"]
    assert pl.read_parquet(BytesIO(response.content)).equals(bundle.observations)
    assert client.get(f"/downloads/{uuid4()}?{signed.query}").status_code == 403
    assert client.get(signed.path).status_code == 403
    assert expiry.tzinfo is not None
    assert client.get("/private/truth").status_code == 404


def test_private_artifact_corruption_and_immutable_reattempt(filesystem):
    wid = uuid4()
    bundle = packet(wid)
    manifest, ref = storage.store_world(wid, bundle)
    assert storage.store_world(wid, bundle) == (manifest, ref)
    (filesystem / "PRIVATE" / "worlds" / str(wid) / "path-0.parquet").write_bytes(b"modified")
    with pytest.raises(OSError, match="Test path"):
        storage.read_world(wid, ref)
    with pytest.raises(OSError, match="verification"):
        storage.store_world(wid, bundle)


def test_concurrent_content_addressed_predictor_storage(filesystem):
    body = storage.json_bytes({"kind": "expression", "expression": {"op": "constant", "value": 1}})
    with ThreadPoolExecutor(max_workers=6) as executor:
        hashes = list(executor.map(storage.save_predictor, [body] * 20))
    assert len(set(hashes)) == 1
    assert storage.load_predictor(hashes[0])["kind"] == "expression"
    assert len(list((filesystem / "PREDICTOR" / "sha256").iterdir())) == 1


def test_private_columns_and_production_fail_closed(filesystem, monkeypatch):
    wid = uuid4()
    bundle = packet(wid)
    bundle.observations = bundle.paths[0]
    with pytest.raises(ValueError, match="public observations"):
        storage.store_world(wid, bundle)
    monkeypatch.setenv("AW_ENV", "production")
    with pytest.raises(RuntimeError, match="requires private R2"):
        storage.sign_observation(wid)
