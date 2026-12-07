"""Decrypt into a newly created, private offline drill directory."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

checkpoint, journal, keys, out = map(Path, sys.argv[1:])
if out.exists() or not checkpoint.is_dir() or not journal.is_dir():
    sys.exit("Provide a checkpoint, independent journal and unused private output path")
out.mkdir(mode=0o700)
decrypt = ["gpg", "--batch", "--no-auto-key-retrieve", "--homedir", str(keys), "--decrypt"]
subprocess.run(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=checkpoint, check=True)
scope = (checkpoint / "scope").read_text().strip()
if scope not in {"bootstrap", "full"}:
    raise ValueError("Invalid snapshot scope")
with (out / "database.dump").open("xb") as stream:
    subprocess.run([*decrypt, checkpoint / "database.gpg"], stdout=stream, check=True)
shutil.copyfile(checkpoint / "marker", out / "marker")


def unpack_inputs(cipher, root):
    root.mkdir(mode=0o700)
    with subprocess.Popen([*decrypt, cipher], stdout=subprocess.PIPE) as child:
        with tarfile.open(fileobj=child.stdout, mode="r|") as archive:
            for member in archive:
                path = Path(member.name)
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError("Unsafe archive member")
                allowed = path.parts and path.parts[0] in {"market", "operator"}
                if not allowed:
                    raise ValueError("Unexpected archive partition")
                dest = root / path
                if member.isdir():
                    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
                elif member.isfile():
                    with archive.extractfile(member) as source, dest.open("xb") as target:
                        shutil.copyfileobj(source, target)
                    dest.chmod(0o600)
                else:
                    raise ValueError("Unexpected archive member type")
        child.stdout.read()
        if child.wait():
            raise ValueError("Decryption failed")


unpack_inputs(checkpoint / "inputs.gpg", out / "inputs")
if subprocess.check_output([*decrypt, journal / "baseline.gpg"]).strip() != b"alphaworlds-production-erasure-v1":
    raise ValueError("Independent journal unavailable")
(out / "journal").mkdir(mode=0o700)
for sealed in journal.glob("*.gpg"):
    if sealed.name == "baseline.gpg":
        continue
    if not re.fullmatch(r"[a-f0-9-]{36}\.json\.gpg", sealed.name):
        raise ValueError("Invalid sealed record name")
    raw = subprocess.check_output([*decrypt, sealed])
    record = json.loads(raw)
    if sealed.name != str(record["request_id"]) + ".json.gpg":
        raise ValueError("Journal record mismatch")
    target = out / "journal" / sealed.stem
    target.write_bytes(raw)
    target.chmod(0o600)
# Archived contents are inert until the restored database identifies its reachable keys.
(out / "archive").mkdir(mode=0o700)
for partition in ("observations", "predictors", "private"):
    (out / "archive" / partition).mkdir(mode=0o700)
count = 0
if scope == "full":
    inventory = json.loads(subprocess.check_output([*decrypt, checkpoint / "inventory.gpg"]))
    for entry in inventory:
        partition, key, sha = (entry[k] for k in ("partition", "key", "sha256"))
        if partition not in ("observations", "predictors", "private") or any(p in ("", ".", "..") for p in key.split("/")):
            raise ValueError("Unsafe object destination")
        if not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise ValueError("Invalid object checksum")
        name = sha + ".gpg"
        if "tag" in entry:  # Checkpoints made before DB-directed collection.
            identity = hashlib.sha256(json.dumps(["alphaworlds-prod-" + partition, key, entry["tag"], entry["size"]]).encode()).hexdigest()
            if identity != entry["id"]:
                raise ValueError("Invalid legacy object identity")
            name = f"{identity}.{sha}.gpg"
        dest = out / "archive" / partition / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            subprocess.run([*decrypt, checkpoint / "objects" / name], stdout=stream, check=True)
        digest = hashlib.sha256()
        with dest.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                digest.update(block)
        if digest.hexdigest() != sha:
            raise ValueError("Artifact checksum mismatch")
        count += 1
print(f"Recovered {scope} archive, verified R2 bytes for {count} objects, independent journal records={len(list((out/'journal').iterdir()))}")
