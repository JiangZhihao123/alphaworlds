"""Verify the restored DB's exact object digests and the child paths in each private world index."""
import hashlib
import json
import re
import sys
from pathlib import Path

root, refs = map(Path, sys.argv[1:])
count = 0


def check(partition, key, expected):
    global count
    if partition not in ("observations", "private", "predictors") or any(p in ("", ".", "..") for p in key.split("/")):
        raise ValueError("Invalid artifact key")
    path = root / partition / key
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError("Restored database/object mismatch")
    count += 1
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
print(f"Verified {count} restored database/index object references")
