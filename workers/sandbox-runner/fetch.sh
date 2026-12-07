#!/bin/sh
# Run on a trusted build machine with crane 0.21.5 in an empty artifact directory.
set -eu
manifest=$(dirname "$0")/artifacts.sha256
crane export python@sha256:23b1477718ab33f0a4ce93553ba085a09ac7ea65171c7f4af028a9aca223ab5d rootfs.tar
curl -fLsS https://storage.googleapis.com/gvisor/releases/release/20261130.0/aarch64/gvisor.tar.zstd -o gvisor.tar.zstd
python3 - "$manifest" <<'PY'
import json
import sys
import urllib.request
from pathlib import Path
for item in Path(sys.argv[1]).read_text().splitlines():
    checksum, filename = item.split()
    if filename.endswith(".whl"):
        pkg = filename.split("-")[0]
        with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/1.44.2/json", timeout=30) as result:
            files = json.load(result)["urls"]
        url = next(f["url"] for f in files if f["filename"] == filename and f["digests"]["sha256"] == checksum)
        urllib.request.urlretrieve(url, filename)
PY
shasum -a 256 -c "$manifest"
