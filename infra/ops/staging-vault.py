#!/usr/bin/env python3
"""Transfer the existing encrypted staging checkpoints from us-2 to a pinned Mac volume."""
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import select
import shutil
import stat
import subprocess
import sys
import tarfile

SERVER = Path("/srv/alphaworlds-staging/backups")
OPERATOR = Path.home() / ".local/share/alphaworlds-staging"
MOUNT = Path("/Volumes/Extreme SSD")
VAULT = MOUNT / "AlphaWorlds-staging-checkpoints"
REMOTE = "/usr/local/libexec/alphaworlds-staging/staging-vault.py"
SSH = ["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
       "-oConnectTimeout=15", "-oServerAliveInterval=15", "-oServerAliveCountMax=2", "us-2",
       "sudo", "-n", REMOTE, "server"]
CIPHERS = ("database.dump.gpg", "objects.tar.gpg")
FILES = (*CIPHERS, "SHA256SUMS")
STAMP = re.compile(r"20[0-9]{6}T[0-9]{6}Z")
RETENTION = dt.timedelta(days=14)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def timestamp(name):
    require(STAMP.fullmatch(name), "Invalid staging checkpoint ID")
    return dt.datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)


def now():
    return dt.datetime.now(dt.timezone.utc)


def directory(path):
    info = path.lstat()
    require(path.resolve() == path.absolute() and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            f"Unexpected directory or permissions: {path}")


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"Unexpected file: {path}")


def ids(root):
    directory(root)
    found = sorted(p.name for p in root.iterdir() if STAMP.fullmatch(p.name))
    for name in found:
        timestamp(name)
        directory(root / name)
    return found


def manifest(folder):
    directory(folder)
    require({p.name for p in folder.iterdir()} == set(FILES), f"Incomplete checkpoint: {folder}")
    for name in FILES:
        regular(folder / name)
    sums = folder / "SHA256SUMS"
    expected_size = sum(64 + 2 + len(name) + 1 for name in CIPHERS)
    require(sums.stat().st_size == expected_size, "Invalid SHA256SUMS length")
    data = sums.read_bytes()
    pattern = b"".join(b"[0-9a-f]{64}  " + re.escape(name.encode()) + b"\n" for name in CIPHERS)
    require(re.fullmatch(pattern, data), "Unexpected SHA256SUMS format")
    return data


def verify(folder):
    data = manifest(folder)
    for name, line in zip(CIPHERS, data.splitlines()):
        digest = hashlib.sha256()
        with (folder / name).open("rb") as src:
            for block in iter(lambda: src.read(1 << 20), b""):
                digest.update(block)
        require(digest.hexdigest().encode() == line[:64], f"Checksum mismatch: {folder / name}")
    return hashlib.sha256(data).hexdigest()


def syncdir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def clear_partial(folder):
    # Only our exact three regular files, even when resuming an interrupted delete.
    directory(folder)
    entries = list(folder.iterdir())
    for p in entries:
        require(p.name in FILES, f"Unexpected entry in {folder}")
        regular(p)
    for p in entries:
        p.unlink()
    folder.rmdir()


def retire(root, name):
    timestamp(name)
    folder = root / name
    manifest(folder)
    target = root / (".retired-" + name)
    folder.rename(target)
    syncdir(root)
    clear_partial(target)


def expire(root, at, *, server=False):
    for path in root.glob(".retired-*"):
        retired_at = timestamp(path.name[len(".retired-"):])
        require(server or retired_at + RETENTION <= at, "Unexpected unexpired retirement")
        clear_partial(path)
    for name in ids(root):
        if timestamp(name) + RETENTION <= at:
            retire(root, name)


def discard(root, name, authorize):
    timestamp(name)
    current = ids(root)
    require(name in current[:-2], "Keep the newest two server checkpoints")
    for keep in current[-2:]:
        verify(root / keep)
    digest = verify(root / name)
    require(authorize(name, digest), "SSD did not confirm exact checkpoint")
    retire(root, name)


def remote_authorize(name, digest):
    print(f"READY {name} {digest}", flush=True)
    return (select.select([sys.stdin], [], [], 90)[0]
            and sys.stdin.readline(150) == f"DISCARD {name} {digest}\n")


def remote(args):
    directory(SERVER)
    require(os.geteuid() == 0, "Server helper requires root")
    if args == ["expire-locked"]:
        # The backup process passes its flock via already-held descriptor 9.
        lock = (SERVER / ".lock").stat()
        inherited = os.fstat(9)
        require((lock.st_dev, lock.st_ino) == (inherited.st_dev, inherited.st_ino), "Wrong lock")
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        expire(SERVER, now(), server=True)
        return
    with (SERVER / ".lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args == ["inventory"]:
            print(json.dumps({n: hashlib.sha256(manifest(SERVER / n)).hexdigest() for n in ids(SERVER)}))
        elif len(args) == 2 and args[0] in ("export", "discard"):
            name = args[1]
            timestamp(name)
            if args[0] == "discard":
                discard(SERVER, name, remote_authorize)
            else:
                manifest(SERVER / name)
                # Published checkpoints are immutable. Never hold maintenance across a WAN copy.
                fcntl.flock(lock, fcntl.LOCK_UN)
                subprocess.run(["tar", "-C", SERVER / name, "-cf", "-", *FILES], check=True)
        else:
            raise ValueError("Invalid server operation")


def mounted(uuid, *, check_vault=True):
    info = plistlib.loads(subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", MOUNT]))
    require(info.get("VolumeUUID") == uuid and info.get("Internal") is False
            and info.get("MountPoint") == str(MOUNT) and info.get("WritableVolume")
            and os.path.ismount(MOUNT), "Expected writable external SSD is unavailable")
    if check_vault:
        directory(VAULT)
        require(VAULT.stat().st_dev == MOUNT.stat().st_dev, "Vault is not on pinned SSD")


def fetch(name, dest):
    cache = OPERATOR / "checkpoints" / name
    if cache.exists():
        manifest(cache)
        for filename in FILES:
            shutil.copyfile(cache / filename, dest / filename)
        return
    with subprocess.Popen([*SSH, "export", name], stdout=subprocess.PIPE) as proc:
        try:
            seen = set()
            with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
                for member in archive:
                    require(member.name in FILES and member.name not in seen and member.isfile()
                            and 0 < member.size <= 512 * 1024**2, "Unexpected archive entry")
                    seen.add(member.name)
                    with (dest / member.name).open("xb") as out:
                        shutil.copyfileobj(archive.extractfile(member), out)
            # GNU tar pads its output to whole records.
            while proc.stdout.read(65536):
                pass
            require(proc.wait() == 0 and seen == set(FILES), "Incomplete SSH export")
        finally:
            proc.stdout.close()


def write_receipt(receipts, name, digest):
    tmp = receipts / ".pending"
    with tmp.open("w") as stream:
        stream.write(digest)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(receipts / name)
    syncdir(receipts)


def publish(root, name, expected, receipts):
    folder = root / name
    tmp = root / (".incoming-" + name)
    new = not folder.exists()
    source = tmp if new else folder
    if new:
        tmp.mkdir(mode=0o700)
    try:
        if new:
            fetch(name, tmp)
        require(verify(source) == expected, "Transferred manifest differs from server")
        for file in CIPHERS:
            subprocess.run(["gpg", "--batch", "--no-options", "--no-tty", "--no-auto-key-retrieve",
                            "--homedir", OPERATOR / "recovery-key", "--output", os.devnull,
                            "--yes", "--decrypt", source / file], check=True)
        for file in FILES:
            with (source / file).open("rb") as stream:
                fcntl.fcntl(stream, fcntl.F_FULLFSYNC)
        syncdir(source)
        if new:
            tmp.rename(folder)
        syncdir(root)
    finally:
        if new and tmp.exists():
            clear_partial(tmp)
    require(verify(folder) == expected, "Published checkpoint differs from server")
    write_receipt(receipts, name, expected)


def confirm(root, uuid, name, digest):
    with subprocess.Popen([*SSH, "discard", name], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            require(proc.stdout.readline() == f"READY {name} {digest}\n", "Server checkpoint changed")
            mounted(uuid)
            require(root.samefile(VAULT) and verify(root / name) == digest, "SSD changed during locked verification")
            mounted(uuid)
            proc.stdin.write(f"DISCARD {name} {digest}\n")
            proc.stdin.flush()
        finally:
            proc.stdin.close()
        require(proc.wait() == 0, "Server did not confirm discard")


def operator(args):
    require(len(args) in (2, 3) and args[0] in ("copy", "sync", "locate"), "Use copy|sync UUID or locate UUID ID")
    mode, uuid = args[:2]
    require(len(args) == (3 if mode == "locate" else 2), "Invalid operator arguments")
    directory(OPERATOR)
    pin = OPERATOR / "vault-volume-uuid"
    regular(pin)
    require(pin.read_text().strip() == uuid, "Volume does not match enrollment")
    mounted(uuid)
    receipts = OPERATOR / "vault-receipts"
    directory(receipts)
    with (OPERATOR / ".vault.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.chdir(VAULT)
        root = Path(".")  # Relative I/O stays on the pinned directory after a forced detach.
        if mode == "locate":
            name = args[2]
            require(timestamp(name) + RETENTION > now(), "Checkpoint expired")
            require(verify(root / name) == (receipts / name).read_text(), "Receipt mismatch")
            print(VAULT / name)
            return
        at = now()
        for p in root.iterdir():
            name = p.name
            if name.startswith((".incoming-", ".retired-")):
                name = name.split("-", 1)[1]
            timestamp(name)
        for p in receipts.iterdir():
            regular(p)
            if p.name != ".pending" and (timestamp(p.name) + RETENTION > at or (root / p.name).exists()):
                require(verify(root / p.name) == p.read_text(), "Retained SSD checkpoint changed")
        inventory = None
        # A crash can publish a directory immediately before committing its receipt.
        unreceipted = [n for n in ids(root) if not (receipts / n).exists()]
        if unreceipted:
            inventory = json.loads(subprocess.check_output([*SSH, "inventory"]))
            for name in unreceipted:
                require(verify(root / name) == inventory.get(name), "Unrecognized SSD checkpoint")
        for partial in root.glob(".incoming-*"):
            clear_partial(partial)
        expire(root, at)
        expire(OPERATOR / "checkpoints", at)
        for p in receipts.iterdir():
            if p.name != ".pending" and timestamp(p.name) + RETENTION <= at:
                p.unlink()
        if inventory is None:
            inventory = json.loads(subprocess.check_output([*SSH, "inventory"]))
        current = sorted(inventory)
        for name in current:
            if timestamp(name) + RETENTION <= at:
                continue
            receipt = receipts / name
            if receipt.exists():
                require(receipt.read_text() == inventory[name], "Server manifest changed")
            else:
                mounted(uuid)
                publish(root, name, inventory[name], receipts)
        if mode == "sync":
            for name in current[:-2]:
                if timestamp(name) + RETENTION > at:
                    confirm(root, uuid, name, inventory[name])
                    print(f"Reclaimed server duplicate {name}", flush=True)
        print(f"{now().isoformat()} verified {len(ids(root))} SSD checkpoints", flush=True)


def install(uuid):
    """Enroll only the explicitly supplied disk identity. Run from a reviewed checkout."""
    mounted(uuid, check_vault=False)
    directory(OPERATOR)
    directory(OPERATOR / "recovery-key")
    pin = OPERATOR / "vault-volume-uuid"
    if pin.exists():
        regular(pin)
        require(pin.read_text().strip() == uuid, "Configured volume identity differs")
        for folder in (VAULT, OPERATOR / "vault-receipts"):
            directory(folder)
    else:
        for folder in (VAULT, OPERATOR / "vault-receipts", OPERATOR / "checkpoints"):
            folder.mkdir(mode=0o700, exist_ok=True)
            directory(folder)
        with pin.open("x") as stream:
            stream.write(uuid + "\n")
    mounted(uuid)
    program = OPERATOR / "staging-vault.py"
    temp = OPERATOR / ".staging-vault.install"
    shutil.copyfile(__file__, temp)
    os.replace(temp, program)
    label = "org.alphaworlds.staging-vault"
    agent = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    gpg = shutil.which("gpg")
    require(gpg, "Operator gpg unavailable")
    log = str(OPERATOR / "vault.log")
    config = {"Label": label, "ProgramArguments": ["/usr/bin/python3", str(program), "sync", uuid],
              "RunAtLoad": True, "StartInterval": 3600, "ProcessType": "Background",
              "EnvironmentVariables": {"PATH": os.path.dirname(gpg) + ":/usr/bin:/bin:/usr/sbin"},
              "StandardOutPath": log, "StandardErrorPath": log}
    with agent.with_suffix(".tmp").open("wb") as stream:
        plistlib.dump(config, stream)
    agent.with_suffix(".tmp").replace(agent)
    domain = "gui/" + str(os.getuid())
    if subprocess.run(["launchctl", "print", domain + "/" + label],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        subprocess.run(["launchctl", "bootout", domain + "/" + label], check=True)
    subprocess.run(["launchctl", "bootstrap", domain, agent], check=True)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["server"]:
        remote(sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == "install":
        install(sys.argv[2])
    else:
        operator(sys.argv[1:])
