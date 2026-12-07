"""Filesystem fixtures for the staging maintenance and operator boundaries."""
import datetime as dt
import hashlib
import importlib.util
import os
from pathlib import Path
import plistlib
import shutil
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "staging_vault", Path(__file__).resolve().parents[2] / "infra/ops/staging-vault.py"
)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


class StagingVaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.names = [f"20261207T11000{i}Z" for i in range(3)]
        for name in self.names:
            folder = self.root / name
            folder.mkdir(mode=0o700)
            lines = []
            for file in v.CIPHERS:
                payload = (file + name).encode()
                (folder / file).write_bytes(payload)
                lines.append(f"{hashlib.sha256(payload).hexdigest()}  {file}\n")
            (folder / "SHA256SUMS").write_text("".join(lines))

    def test_both_exact_files_and_manifest_required(self):
        name = self.names[0]
        path = self.root / name
        agreed = v.verify(path)
        for file in v.FILES:
            with self.subTest(file=file):
                src = path / file
                before = src.read_bytes()
                src.write_bytes(before + b"x")
                with self.assertRaises(ValueError):
                    v.discard(self.root, name, lambda _, digest: digest == agreed)
                src.write_bytes(before)
        with self.assertRaises(ValueError):
            v.discard(self.root, "../" + name, lambda *_: True)
        with self.assertRaises(ValueError):
            v.discard(self.root, name, lambda *_: False)
        v.discard(self.root, name, lambda n, digest: n == name and digest == agreed)
        self.assertEqual(v.ids(self.root), self.names[1:])

    def test_keep_two_complete_verified(self):
        for keep in self.names[-2:]:
            with self.assertRaises(ValueError):
                v.discard(self.root, keep, lambda *_: True)
        (self.root / self.names[-1] / v.CIPHERS[1]).write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            v.discard(self.root, self.names[0], lambda *_: True)
        self.assertEqual(v.ids(self.root), self.names)

    def test_age_boundary_uses_id_even_for_sole_copy(self):
        name = self.names[0]
        marker = self.root / "other-project"
        marker.write_text("unrelated")
        at = v.timestamp(name) + dt.timedelta(days=14)
        v.expire(self.root, at - dt.timedelta(microseconds=1))
        self.assertEqual(v.ids(self.root), self.names)
        v.expire(self.root, at)
        self.assertEqual(v.ids(self.root), self.names[1:])
        v.expire(self.root, at + dt.timedelta(seconds=2))
        self.assertEqual(v.ids(self.root), [])
        self.assertEqual(marker.read_text(), "unrelated")

    def test_16_daily_snapshots_keep_14_recoverable_and_two_server_copies(self):
        server = self.root / "server"
        ssd = self.root / "ssd"
        for path in (server, ssd):
            path.mkdir(mode=0o700)
        start = v.timestamp(self.names[0])
        for day in range(16):
            at = start + dt.timedelta(days=day)
            name = at.strftime("%Y%m%dT%H%M%SZ")
            shutil.copytree(self.root / self.names[0], server / name)
            shutil.copytree(server / name, ssd / name)
            v.expire(ssd, at)
            for old in v.ids(server)[:-2]:
                v.discard(server, old, lambda n, digest: v.verify(ssd / n) == digest)
            expected = [(start + dt.timedelta(days=i)).strftime("%Y%m%dT%H%M%SZ")
                        for i in range(max(0, day - 13), day + 1)]
            self.assertEqual(v.ids(ssd), expected)
            self.assertEqual(v.ids(server), expected[-2:])
            self.assertEqual(sum((ssd / n / v.CIPHERS[0]).stat().st_size for n in v.ids(ssd)),
                             len(expected) * (server / name / v.CIPHERS[0]).stat().st_size)

    def test_unexpected_links_files_and_interrupted_expiry(self):
        folder = self.root / self.names[0]
        (folder / "surprise").touch()
        with self.assertRaises(ValueError):
            v.retire(self.root, folder.name)
        (folder / "surprise").unlink()
        (folder / v.CIPHERS[0]).unlink()
        (folder / v.CIPHERS[0]).symlink_to(self.root / self.names[1] / v.CIPHERS[0])
        with self.assertRaises(ValueError):
            v.retire(self.root, folder.name)
        (folder / v.CIPHERS[0]).unlink()
        pending = self.root / (".retired-" + folder.name)
        folder.rename(pending)
        with self.assertRaises(ValueError):
            v.expire(self.root, v.timestamp(self.names[0]))
        v.expire(self.root, v.timestamp(self.names[0]) + v.RETENTION)
        self.assertFalse(pending.exists())
        self.assertEqual(v.ids(self.root), self.names[1:])

    def test_wrong_unmounted_or_internal_disk_aborts_before_ssh(self):
        valid = {"VolumeUUID": "expected", "Internal": False, "MountPoint": str(v.MOUNT),
                 "WritableVolume": True}
        for change, mounted in [({"VolumeUUID": "other"}, True), ({}, False), ({"Internal": True}, True)]:
            with patch.object(v.subprocess, "check_output",
                              return_value=plistlib.dumps({**valid, **change})) as calls, \
                    patch.object(os.path, "ismount", return_value=mounted), self.assertRaises(ValueError):
                v.mounted("expected")
            self.assertEqual(calls.call_count, 1)

    def test_missing_or_modified_receipted_checkpoint_aborts_before_ssh(self):
        state = self.root / "state"
        state.mkdir(mode=0o700)
        (state / "vault-volume-uuid").write_text("expected\n")
        receipts = state / "vault-receipts"
        receipts.mkdir(mode=0o700)
        folder = self.root / self.names[0]
        (receipts / folder.name).write_text(v.verify(folder))
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        # A dedicated vault has no unrelated directories.
        vault = self.root / "vault"
        vault.mkdir(mode=0o700)
        for failure in ("missing", "modified"):
            if failure == "modified":
                folder.rename(vault / folder.name)
                (vault / folder.name / v.CIPHERS[0]).write_bytes(b"modified")
            with patch.object(v, "OPERATOR", state), patch.object(v, "VAULT", vault), \
                    patch.object(v, "mounted"), patch.object(v, "now", return_value=v.timestamp(self.names[1])), \
                    patch.object(v.subprocess, "check_output") as ssh, self.assertRaises((ValueError, OSError)):
                v.operator(["sync", "expected"])
            ssh.assert_not_called()


if __name__ == "__main__":
    unittest.main()
