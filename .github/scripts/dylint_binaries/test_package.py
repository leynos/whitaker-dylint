"""Tests for package.py and smoke.py.

python3 -I .github/scripts/dylint_binaries/test_package.py
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE / "package.py"
EPOCH = "1700000000"
VERSION = "6.6.0"


def make_target_dir(root: Path, target: str, mtime: float) -> Path:
    """Create `<root>/<target>/release/` holding dummy tool binaries with the given mtime."""
    release = root / target / "release"
    release.mkdir(parents=True)
    suffix = ".exe" if "windows" in target else ""
    for tool in ("cargo-dylint", "dylint-link"):
        binary = release / f"{tool}{suffix}"
        binary.write_bytes(f"#!/bin/sh\necho {tool}\n".encode())
        os.utime(binary, (mtime, mtime))
    return root


class PackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def package(
        self, target: str, target_dir: Path, out: Path
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-I",
                str(PACKAGE),
                target,
                VERSION,
                str(target_dir),
                str(out),
            ],
            env={**os.environ, "SOURCE_DATE_EPOCH": EPOCH},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_tgz_layout_and_sidecar_format(self) -> None:
        target = "x86_64-unknown-linux-gnu"
        out = self.root / "out"
        result = self.package(
            target, make_target_dir(self.root / "t", target, 1.0), out
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for tool in ("cargo-dylint", "dylint-link"):
            stem = f"{tool}-{target}-v{VERSION}"
            archive = out / f"{stem}.tgz"
            with tarfile.open(archive) as tar:
                members = {m.name: m for m in tar.getmembers()}
            self.assertEqual(set(members), {stem, f"{stem}/{tool}"})
            binary = members[f"{stem}/{tool}"]
            self.assertEqual(
                (binary.uid, binary.gid, binary.mode, int(binary.mtime)),
                (0, 0, 0o755, int(EPOCH)),
            )
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertEqual(
                (out / f"{archive.name}.sha256").read_text(),
                f"{digest}  {archive.name}\n",
            )

    def test_archives_do_not_depend_on_file_times_or_location(self) -> None:
        target = "aarch64-apple-darwin"
        first = self.package(
            target, make_target_dir(self.root / "a", target, 1.0), self.root / "out-a"
        )
        second = self.package(
            target,
            make_target_dir(self.root / "b", target, time.time()),
            self.root / "out-b",
        )
        self.assertEqual((first.returncode, second.returncode), (0, 0))
        for name in sorted(p.name for p in (self.root / "out-a").iterdir()):
            self.assertEqual(
                (self.root / "out-a" / name).read_bytes(),
                (self.root / "out-b" / name).read_bytes(),
                name,
            )

    def test_windows_target_is_a_zip_with_the_exe_member(self) -> None:
        target = "x86_64-pc-windows-msvc"
        out = self.root / "out"
        result = self.package(
            target, make_target_dir(self.root / "t", target, 1.0), out
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        stem = f"cargo-dylint-{target}-v{VERSION}"
        archive = out / f"{stem}.zip"
        with zipfile.ZipFile(archive) as zf:
            self.assertEqual(zf.namelist(), [f"{stem}/cargo-dylint.exe"])
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(
            (out / f"{archive.name}.sha256").read_text(), f"{digest}  {archive.name}\n"
        )

    def test_a_missing_binary_is_an_error(self) -> None:
        target = "x86_64-unknown-linux-gnu"
        target_dir = make_target_dir(self.root / "t", target, 1.0)
        (target_dir / target / "release" / "dylint-link").unlink()
        result = self.package(target, target_dir, self.root / "out")
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing", result.stderr)


if __name__ == "__main__":
    unittest.main()
