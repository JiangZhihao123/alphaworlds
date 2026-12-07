"""Run inside the pinned SDK image. Output one tar stream, with one GET per new version."""
import hashlib
import io
import json
import os
import re
import sys
import tarfile

import boto3
from botocore.config import Config


def add(archive, name, stream, size):
    member = tarfile.TarInfo(name)
    member.size = size
    archive.addfile(member, stream)


def main():
    known, indexes = json.load(sys.stdin)
    known = set(known)
    endpoint = os.environ["AWS_ENDPOINT_URL_S3"]
    if not re.fullmatch(r"https://[a-f0-9]{32}\.r2\.cloudflarestorage\.com", endpoint):
        raise ValueError("Invalid private R2 endpoint")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="auto",
                          config=Config(retries={"total_max_attempts": 1}, read_timeout=30))
    entries = []
    # A partial inventory cannot become a backup. Bound all classes before the first GET.
    for partition in ("observations", "predictors", "private"):
        bucket = "alphaworlds-prod-" + partition
        page = client.list_objects_v2(Bucket=bucket, MaxKeys=1000)
        if page.get("IsTruncated"):
            raise ValueError("Inventory exceeds authorized list budget")
        for item in page.get("Contents", []):
            key, tag, size = item["Key"], item["ETag"], item["Size"]
            if any(part in ("", ".", "..") for part in key.split("/")):
                raise ValueError("Unsafe recovery path")
            identity = hashlib.sha256(json.dumps([bucket, key, tag, size]).encode()).hexdigest()
            entries.append(dict(partition=partition, key=key, tag=tag, size=size, id=identity))
    def world_index(entry):
        return entry["partition"] == "private" and re.fullmatch(r"worlds/[0-9a-f-]{36}/index\.json", entry["key"])
    new = [e for e in entries if e["id"] not in known or (world_index(e) and e["id"] not in indexes)]
    if len(new) > int(os.environ["AW_BACKUP_MAX_GETS"]) or sum(e["size"] for e in new) > 256 * 1024**2:
        raise ValueError("Increment exceeds approved request or disk budget")
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for entry in new:
            response = client.get_object(Bucket="alphaworlds-prod-" + entry["partition"],
                                         Key=entry["key"], IfMatch=entry["tag"])
            with response["Body"] as body:
                if response["ContentLength"] != entry["size"] or response["ETag"] != entry["tag"]:
                    raise ValueError("Object version changed")
                if world_index(entry):
                    if entry["size"] > 8 * 1024**2:
                        raise ValueError("World index exceeds memory budget")
                    data = body.read()
                    index = json.loads(data)
                    if entry["key"] != f"worlds/{index['world_id']}/index.json":
                        raise ValueError("World index mismatch")
                    entry["dependencies"] = [index["observation_sha256"], *index["paths"]]
                    add(archive, entry["id"], io.BytesIO(data), entry["size"])
                else:
                    add(archive, entry["id"], body, entry["size"])
        data = json.dumps(entries).encode()
        add(archive, "inventory.json", io.BytesIO(data), len(data))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"R2 backup failed ({type(exc).__name__})")
