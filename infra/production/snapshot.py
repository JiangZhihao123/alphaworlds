"""Assemble self-contained incremental R2 checkpoints and expire dated snapshot directories."""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

ENCRYPT = ["gpg", "--batch", "--no-options", "--no-tty", "--no-auto-key-locate", "--compress-algo", "none",
           "--recipient-file", "/etc/alphaworlds-production/backup-recipient.gpg", "--encrypt"]
ID = re.compile(r"[0-9a-f]{64}")


def receive(destination, previous, image):
    # Each file name binds immutable provider version and an independently computed plaintext hash.
    objects = destination / "objects"
    objects.mkdir()
    known = {}
    if previous.exists():
        for path in previous.iterdir():
            identity, checksum, suffix = path.name.split(".")
            if not ID.fullmatch(identity) or not ID.fullmatch(checksum) or suffix != "gpg":
                raise ValueError("Invalid prior object")
            known[identity] = path
    program = "/usr/local/libexec/alphaworlds-production/r2-stream.py"
    state = Path("/srv/alphaworlds-production/work")
    # Charge the maximum number of requests before any outbound I/O, including failed attempts.
    month, lists, gets, per_run = Path("/etc/alphaworlds-production/backup-budget").read_text().split()
    budget = int(per_run)
    if month != dt.datetime.now(dt.timezone.utc).strftime("%Y-%m") or not 0 <= budget <= 1000:
        raise ValueError("No current R2 allowance")
    with sqlite3.connect(state / "requests.sqlite") as ledger:
        # A missing ledger must be reconciled manually; reinstall never resets counters.
        row = ledger.execute("SELECT lists,gets FROM usage WHERE month=?", (month,)).fetchone()
        if row is None or row[0] + 3 > int(lists) or row[1] + budget > int(gets):
            raise ValueError("R2 budget exhausted or uninitialized")
        ledger.execute("UPDATE usage SET lists=lists+3,gets=gets+? WHERE month=?", (budget, month))
    cache = state / "world-index-dependencies.json"
    indexes = json.loads(cache.read_text()) if cache.exists() else {}
    command = ["docker", "run", "--rm", "-i", "--pull=never", "--read-only", "--cap-drop=ALL",
               "--security-opt=no-new-privileges", "--user=10001:10001", "--memory=96m", "--cpus=0.25",
               "--pids-limit=24", "--log-driver=none", "--env-file=/etc/alphaworlds-production/backup-r2.env",
               "-e", "AWS_EC2_METADATA_DISABLED=true", "-e", f"AW_BACKUP_MAX_GETS={budget}",
               "-v", f"{program}:/backup.py:ro", image, "python", "/backup.py"]
    inventory = None
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as remote:
        remote.stdin.write(json.dumps([list(known),list(indexes)]).encode())
        remote.stdin.close()
        with tarfile.open(fileobj=remote.stdout, mode="r|") as archive:
            for member in archive:
                if not member.isfile() or inventory is not None:
                    raise ValueError("Invalid artifact stream")
                with archive.extractfile(member) as source:
                    if member.name == "inventory.json":
                        inventory = json.load(source)
                        continue
                    if not ID.fullmatch(member.name):
                        raise ValueError("Invalid artifact version")
                    target = objects / member.name
                    sha = hashlib.sha256()
                    with target.open("xb") as sink, subprocess.Popen(ENCRYPT, stdin=subprocess.PIPE, stdout=sink) as cipher:
                        while block := source.read(1024 * 1024):
                            sha.update(block)
                            cipher.stdin.write(block)
                        cipher.stdin.close()
                        if cipher.wait():
                            raise ValueError("Artifact encryption failed")
                    final = objects / f"{member.name}.{sha.hexdigest()}.gpg"
                    target.rename(final)
                    known[member.name] = final
        # Drain tar block padding before waiting for the producer.
        remote.stdout.read()
        if remote.wait() or inventory is None:
            raise ValueError("R2 inventory incomplete")
    sums = {}
    if previous.exists():
        for row in (previous.parent / "SHA256SUMS").read_text().splitlines():
            digest, name = row.split(maxsplit=1)
            sums[name.removeprefix("./")] = digest
    for entry in inventory:
        path = known[entry["id"]]
        if path.parent != objects:
            previous_hash = hashlib.sha256()
            with path.open("rb") as source:
                while block := source.read(1024 * 1024):
                    previous_hash.update(block)
            if previous_hash.hexdigest() != sums.get("objects/" + path.name):
                raise ValueError("Prior ciphertext failed integrity verification")
            os.link(path, objects / path.name)
        entry["sha256"] = path.name.split(".")[1]
    checksums = {(e["partition"], e["key"]): e["sha256"] for e in inventory}
    def require(partition, key, digest):
        if not isinstance(digest, str) or not ID.fullmatch(digest) or checksums.get((partition, key)) != digest:
            raise ValueError("Missing or mismatched referenced object")
    for row in (destination / "references").read_text().splitlines():
        require(*json.loads(row))
    current_indexes = {}
    for entry in inventory:
        if entry["partition"] == "private" and re.fullmatch(r"worlds/[0-9a-f-]{36}/index\.json", entry["key"]):
            world = entry["key"].split("/")[1]
            deps = entry.pop("dependencies", None) or indexes[entry["id"]]
            require("observations", f"assigned/{world}/observations.parquet", deps[0])
            for i, checksum in enumerate(deps[1:]):
                require("private", f"worlds/{world}/path-{i}.parquet", checksum)
            current_indexes[entry["id"]] = deps
    pending = cache.with_suffix(".pending")
    pending.write_text(json.dumps(current_indexes))
    pending.replace(cache)
    with (destination / "inventory.gpg").open("xb") as sink:
        subprocess.run(ENCRYPT, input=json.dumps(inventory).encode(), stdout=sink, check=True)
    print(f"R2 objects={len(inventory)} new_gets={sum(p.parent == objects for p in known.values())} lists=3")


def expire(root):
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=14)
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink() and re.fullmatch(r"20\d{6}T\d{6}Z", path.name):
            timestamp = dt.datetime.strptime(path.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
            if timestamp <= cutoff:
                shutil.rmtree(path)


if __name__ == "__main__":
    if sys.argv[1] == "expire":
        expire(Path(sys.argv[2]))
    elif sys.argv[1] == "receive":
        receive(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
    else:
        sys.exit("Unknown action")
