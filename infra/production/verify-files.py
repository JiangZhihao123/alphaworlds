"""Materialize only the restored DB's reachable graph in a new, private object namespace."""
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

root, refs = map(Path, sys.argv[1:])
archive = root / "archive"
partitions = ("observations", "private", "predictors")
source = archive if archive.is_dir() else root
required = {}


def check(partition, key, expected):
    if partition not in partitions or any(p in ("", ".", "..") for p in key.split("/")):
        raise ValueError("Invalid artifact key")
    name = Path(partition) / key
    path = source / name
    if name in required:
        if required[name] != expected:
            raise ValueError("Conflicting restored references")
        return path
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError("Restored database/object mismatch")
    required[name] = expected
    return path


for line in refs.read_text().splitlines():
    partition, key, digest = json.loads(line)
    path = check(partition, key, digest)
    if partition == "private" and re.fullmatch(r"worlds/[a-f0-9-]{36}/index\.json", key):
        doc = json.loads(path.read_bytes())
        world = key.split("/")[1]
        if doc["world_id"] != world:
            raise ValueError("Restored index belongs to another world")
        check("observations", f"assigned/{world}/observations.parquet", doc["observation_sha256"])
        for i, expected in enumerate(doc["paths"]):
            check("private", f"worlds/{world}/path-{i}.parquet", expected)

# A previously extracted broad checkpoint must be unpacked afresh if it has extra active keys.
active = {p.relative_to(root) for kind in partitions for p in (root / kind).rglob("*") if p.is_file()}
if active - required.keys():
    raise ValueError("Unexpected active objects; unpack the checkpoint into a fresh directory")
if source == archive:
    for kind in partitions:
        (root / kind).mkdir(mode=0o700, exist_ok=True)
    for name in required:
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            if not dest.samefile(source / name):
                raise ValueError("Active path does not belong to this restore")
        else:
            os.link(source / name, dest)
    # Replay must be able to remove the last plaintext link to an erased report or predictor.
    shutil.rmtree(archive)
print(f"Verified and selected {len(required)} DB-referenced objects")
