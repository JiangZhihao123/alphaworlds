"""Fetch the pinned CC BY archive into private storage. Run in the AlphaWorlds environment."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from alphaworlds_core.realistic_market import (
    FILE_BYTES,
    FILE_MD5,
    FILE_SHA256,
    FILE_URL,
    FILENAME,
    RECORD,
    verify_archive,
)


def save(path: Path, data: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp_path = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.replace(tmp_path, path)
        finally:
            tmp_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--directory", type=Path, default=Path(__file__).resolve().parents[1] / "data"
    )
    directory = parser.parse_args().directory
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with urlopen(f"https://zenodo.org/api/records/{RECORD}", timeout=60) as response:
        metadata = response.read()
    record = json.loads(metadata)
    item = next(f for f in record["files"] if f["key"] == FILENAME)
    if (
        str(record["id"]) != RECORD
        or record["metadata"]["license"]["id"] != "cc-by-4.0"
        or item["checksum"] != f"md5:{FILE_MD5}"
        or item["size"] != FILE_BYTES
    ):
        raise ValueError("Zenodo record, rights or publisher checksum changed")
    target = directory / FILENAME
    if target.exists():
        data = target.read_bytes()
    else:
        with urlopen(FILE_URL, timeout=120) as response:
            data = response.read(FILE_BYTES + 1)
    verify_archive(data)
    if hashlib.md5(data, usedforsecurity=False).hexdigest() != FILE_MD5:
        raise ValueError("Archive does not match the publisher's MD5")
    if not target.exists():
        save(target, data)
    save(directory / f"zenodo-{RECORD}.json", metadata)
    print(f"{target.resolve()}  {len(data)} bytes  sha256 {FILE_SHA256}  CC BY 4.0")


if __name__ == "__main__":
    main()
