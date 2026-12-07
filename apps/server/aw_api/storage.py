"""Immutable artifacts with separate authorities for observations, submissions and truth."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import boto3
import polars as pl
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from itsdangerous import BadData, URLSafeTimedSerializer


Kind = Literal["observation", "predictor", "private"]
TTL_SECONDS = 900
router = APIRouter()
PRICE_FIELDS = frozenset(("open", "high", "low", "close", "volume"))
OBSERVABLE_FIELDS = PRICE_FIELDS | {"row_id", "asset_id", "timestamp", "funding_rate", "open_interest"}


def json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _backend() -> str:
    backend = os.getenv("AW_STORAGE", "filesystem")
    if backend not in ("filesystem", "r2"):
        raise ValueError("Unknown artifact store")
    if os.getenv("AW_ENV") == "production" and backend != "r2":
        raise RuntimeError("Production requires private R2 storage")
    return backend


def _path(kind: Kind, key: str) -> Path:
    return Path(os.environ[f"AW_{kind.upper()}_DIR"]) / key


@lru_cache(maxsize=8)
def _r2_client(kind: Kind, *, single_attempt: bool = False):
    prefix = f"AW_R2_{kind.upper()}"
    endpoint = os.environ["AW_R2_ENDPOINT"]
    if urlsplit(endpoint).scheme != "https":
        raise ValueError("R2 endpoint must use HTTPS")
    return boto3.client(
        "s3", endpoint_url=endpoint, region_name="auto",
        aws_access_key_id=os.environ[f"{prefix}_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ[f"{prefix}_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=30,
                      retries={"total_max_attempts": 1} if single_attempt else None),
    )


def _bucket(kind: Kind) -> str:
    return os.environ[f"AW_R2_{kind.upper()}_BUCKET"]


def _limit(kind: Kind, key: str) -> int:
    if key.endswith(".parquet"):
        return 128 * 1024 * 1024
    return (2 if kind == "predictor" else 8) * 1024 * 1024


def _read(kind: Kind, key: str, *, expected_size: int | None = None) -> bytes:
    limit = _limit(kind, key) if expected_size is None else min(expected_size, _limit(kind, key))
    if _backend() == "filesystem":
        body = _path(kind, key).open("rb")
        size = os.fstat(body.fileno()).st_size
    else:
        response = _r2_client(kind).get_object(Bucket=_bucket(kind), Key=key)
        body, size = response["Body"], response["ContentLength"]
    try:
        if size > limit or (expected_size is not None and size != expected_size):
            raise OSError("Stored artifact length failed verification")
        result = BytesIO()
        while chunk := body.read(min(1024 * 1024, size - result.tell() + 1)):
            result.write(chunk)
            if result.tell() > size:
                raise OSError("Stored artifact exceeds its declared length")
        if result.tell() != size:
            raise OSError("Incomplete stored artifact")
        return result.getvalue()
    finally:
        body.close()


def _put(kind: Kind, key: str, body: bytes, content_type: str) -> str:
    """First writer publishes a complete object. A retry must verify identical bytes."""
    if len(body) > _limit(kind, key):
        raise ValueError("Artifact exceeds the storage contract")
    checksum = digest(body)
    if _backend() == "filesystem":
        path = _path(kind, key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        with tempfile.NamedTemporaryFile(dir=path.parent) as pending:
            pending.write(body)
            pending.flush()
            os.fsync(pending.fileno())
            os.fchmod(pending.fileno(), 0o640)
            try:
                os.link(pending.name, path)
            except FileExistsError:
                pass
    else:
        try:
            _r2_client(kind).put_object(
                Bucket=_bucket(kind), Key=key, Body=body, IfNoneMatch="*",
                ContentType=content_type, CacheControl="private, no-store",
                Metadata={"sha256": checksum},
            )
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
    if not hmac.compare_digest(digest(_read(kind, key, expected_size=len(body))), checksum):
        raise OSError("Stored artifact failed SHA-256 verification")
    return checksum


def _observation_key(world_id: UUID) -> str:
    return f"assigned/{UUID(str(world_id))}/observations.parquet"


def _local_signer() -> URLSafeTimedSerializer:
    secret = os.environ["AW_DOWNLOAD_SECRET"]
    if len(secret.encode("utf-8")) < 32:
        raise ValueError("AW_DOWNLOAD_SECRET needs at least 32 bytes")
    return URLSafeTimedSerializer(secret, salt="alphaworlds-observations-v1",
                                  signer_kwargs={"digest_method": hashlib.sha256})


def sign_observation(world_id: UUID) -> tuple[str, datetime]:
    key = _observation_key(world_id)
    expiry = datetime.now(UTC) + timedelta(seconds=TTL_SECONDS)
    if _backend() == "r2":
        url = _r2_client("observation").generate_presigned_url(
            "get_object", Params={"Bucket": _bucket("observation"), "Key": key},
            ExpiresIn=TTL_SECONDS,
        )
    else:
        ticket = _local_signer().dumps(str(world_id))
        url = f"{os.environ['PUBLIC_BASE_URL'].rstrip('/')}/downloads/{world_id}?ticket={ticket}"
    return url, expiry


@router.get("/downloads/{world_id}", include_in_schema=False)
def download_observation(world_id: UUID, ticket: str = ""):
    if _backend() != "filesystem":
        raise HTTPException(404)
    try:
        subject = _local_signer().loads(ticket, max_age=TTL_SECONDS)
    except BadData:
        raise HTTPException(403, "Download link is invalid or expired.") from None
    if subject != str(world_id):
        raise HTTPException(403, "Download link does not match this world.")
    path = _path("observation", _observation_key(world_id))
    if not path.is_file():
        raise HTTPException(404, "Observations are unavailable.")
    return FileResponse(path, filename="observations.parquet", media_type="application/octet-stream",
                        headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})


def save_predictor(source: bytes) -> str:
    checksum = digest(source)
    return _put("predictor", f"sha256/{checksum}.json", source, "application/json")


def load_predictor(checksum: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("Invalid predictor digest")
    source = _read("predictor", f"sha256/{checksum}.json")
    if not hmac.compare_digest(checksum, digest(source)):
        raise OSError("Stored predictor failed SHA-256 verification")
    return json.loads(source)


def observable(name: str) -> bool:
    return name in OBSERVABLE_FIELDS or re.fullmatch(r"feature_[0-9]+", name) is not None


def predictor_inputs(frame: pl.DataFrame) -> pl.DataFrame:
    """Work from an allowlist. Private paired-background columns also stay on the worker."""
    if not {"row_id", "asset_id", "timestamp"} <= set(frame.columns):
        raise ValueError("Missing observable identifiers")
    return frame.select(name for name in frame.columns if observable(name))


def _parquet_bytes(frame: pl.DataFrame) -> bytes:
    buffer = BytesIO()
    frame.write_parquet(buffer, compression="zstd", statistics=False)
    return buffer.getvalue()


def store_world(world_id: UUID, bundle) -> tuple[dict, str]:
    """Verify the published observations and all private objects before publishing the DB pointer."""
    if str(bundle.manifest["world_id"]) != str(world_id):
        raise ValueError("World identifiers do not match")
    training = bundle.manifest["mode"] == "training"
    public_columns = bundle.observations.columns
    if any(not observable(name) and not (training and name == "target_return") for name in public_columns):
        raise ValueError("Unexpected field in public observations")
    if len(bundle.paths) < 3:
        raise ValueError("A world requires three independent test paths")
    # Reconstruct every nested public field from the observed frame and the versioned rules.
    # A future diagnostic added to a generator's manifest cannot flow into a blind assignment.
    mode = bundle.manifest["mode"]
    if bundle.manifest["world_type"] == "realistic":
        from alphaworlds_core.realistic import build_realistic_manifest

        manifest = build_realistic_manifest(world_id=world_id, mode=mode, observations=bundle.observations)
    elif bundle.manifest["world_type"] == "controlled":
        from alphaworlds_core.worlds import build_manifest

        manifest = build_manifest(world_id=world_id, mode=mode, world_type="controlled", observations=bundle.observations)
    else:
        raise ValueError("Unknown world type")
    obs = _parquet_bytes(bundle.observations)
    checksum = _put("observation", _observation_key(world_id), obs, "application/octet-stream")
    manifest.update(row_count=bundle.observations.height, byte_size=len(obs), sha256=checksum)
    hashes = []
    for i, path in enumerate(bundle.paths):
        if not {"target_return", "oracle"} <= set(path.columns):
            raise ValueError("Private path is missing scoring fields")
        key = f"worlds/{world_id}/path-{i}.parquet"
        hashes.append(_put("private", key, _parquet_bytes(path), "application/octet-stream"))
    index = json_bytes({"world_id": str(world_id), "observation_sha256": checksum,
                        "paths": hashes, "truth": bundle.truth, "provenance": bundle.provenance})
    ref = _put("private", f"worlds/{world_id}/index.json", index, "application/json")
    return manifest, ref


@dataclass(frozen=True)
class StoredWorld:
    observations: pl.DataFrame
    paths: list[pl.DataFrame]
    truth: dict
    provenance: dict


def read_world(world_id: UUID, ref: str) -> StoredWorld:
    world_id = UUID(str(world_id))
    raw = _read("private", f"worlds/{world_id}/index.json")
    if not hmac.compare_digest(ref, digest(raw)):
        raise OSError("Private world index failed verification")
    index = json.loads(raw)
    if index["world_id"] != str(world_id):
        raise ValueError("Private index belongs to another world")
    public = _read("observation", _observation_key(world_id))
    if not hmac.compare_digest(index["observation_sha256"], digest(public)):
        raise OSError("Observations failed verification")
    paths = []
    for i, expected in enumerate(index["paths"]):
        value = _read("private", f"worlds/{world_id}/path-{i}.parquet")
        if not hmac.compare_digest(expected, digest(value)):
            raise OSError("Test path failed verification")
        paths.append(pl.read_parquet(BytesIO(value)))
    return StoredWorld(pl.read_parquet(BytesIO(public)), paths, index["truth"], index["provenance"])


def save_calibration(document: dict) -> str:
    body = json_bytes(document)
    return _put("private", f"calibration/{digest(body)}.json", body, "application/json")


def load_calibration(ref: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", ref):
        raise ValueError("Invalid private calibration reference")
    body = _read("private", f"calibration/{ref}.json")
    if not hmac.compare_digest(digest(body), ref):
        raise OSError("Calibration snapshot failed SHA-256 verification")
    return json.loads(body)


def store_report(evaluation_id: UUID, result: dict) -> str:
    body = json_bytes(result)
    key = f"reports/{UUID(str(evaluation_id))}/{digest(body)}.json"
    _put("private", key, body, "application/json")
    return key
