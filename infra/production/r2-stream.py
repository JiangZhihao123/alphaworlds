"""Fetch only the immutable object graph of an exported database snapshot."""
import hashlib
import io
import json
import os
import re
import sys
import tarfile
from collections import deque

import boto3
from botocore.config import Config


def add(archive, name, stream, size):
    member = tarfile.TarInfo(name)
    member.size = size
    archive.addfile(member, stream)


def collect(client, archive, references, cached, indexes, allowance):
    pending = deque(references)
    manifest = {}
    downloaded = set()
    calls = total = 0
    while pending:
        partition, key, sha = pending.popleft()
        if partition not in {"observations", "private", "predictors"} or not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError("Invalid DB artifact digest")
        if not key or any(p in ("", ".", "..") for p in key.split("/")):
            raise ValueError("Invalid DB artifact key")
        if (partition, key) in manifest:
            if manifest[partition, key]["sha256"] != sha:
                raise ValueError("Conflicting checkpoint digests")
            continue
        entry = dict(partition=partition, key=key, sha256=sha)
        manifest[partition, key] = entry
        world = re.fullmatch(r"worlds/([0-9a-f-]{36})/index\.json", key) if partition == "private" else None
        deps = indexes.get(sha) if world else None
        if (sha not in cached and sha not in downloaded) or (world and deps is None):
            if calls >= allowance:
                raise ValueError("Increment exceeds approved GET allowance")
            calls += 1
            result = client.get_object(Bucket="alphaworlds-prod-" + partition, Key=key)
            with result["Body"] as body:
                size = result["ContentLength"]
                total += size
                if total > 256 * 1024**2:
                    raise ValueError("Increment exceeds disk budget")
                if world:
                    if size > 8 * 1024**2:
                        raise ValueError("World index exceeds size limit")
                    data = body.read()
                    if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
                        raise ValueError("World index does not match DB snapshot")
                    index = json.loads(data)
                    deps = [index["world_id"], index["observation_sha256"], *index["paths"]]
                    if sha not in downloaded:
                        add(archive, sha, io.BytesIO(data), size)
                else:
                    add(archive, sha, body, size)
                downloaded.add(sha)
        if world:
            if deps[0] != world[1] or len(deps) < 3:
                raise ValueError("World index identity or path set invalid")
            entry["dependencies"] = deps
            pending.append(("observations", f"assigned/{world[1]}/observations.parquet", deps[1]))
            for i, checksum in enumerate(deps[2:]):
                pending.append(("private", f"worlds/{world[1]}/path-{i}.parquet", checksum))
    return list(manifest.values()), calls


def main():
    references, cached, indexes = json.load(sys.stdin)
    endpoint = os.environ["AWS_ENDPOINT_URL_S3"]
    if not re.fullmatch(r"https://[a-f0-9]{32}\.r2\.cloudflarestorage\.com", endpoint):
        raise ValueError("Invalid private R2 endpoint")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="auto",
                          config=Config(retries={"total_max_attempts": 1}, read_timeout=30))
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        inventory, calls = collect(client, archive, references, set(cached), indexes, int(os.environ["AW_BACKUP_MAX_GETS"]))
        data = json.dumps([inventory, calls]).encode()
        add(archive, "inventory.json", io.BytesIO(data), len(data))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"R2 backup failed ({type(exc).__name__})")
