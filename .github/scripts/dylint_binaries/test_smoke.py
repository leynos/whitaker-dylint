"""Tests for smoke.py, which checks packaged archives the way a consumer would.

    python3 -I .github/scripts/dylint_binaries/test_smoke.py

The fake `cargo-dylint` is a shell script, so these tests run on POSIX hosts only.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMOKE = HERE / "smoke.py"
PACKAGE = HERE / "package.py"
TARGET = "x86_64-unknown-linux-gnu"
VERSION = "6.6.0"


@unittest.skipIf(os.name == "nt", "the fake binary is a shell script")
class SmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def build(self, reported: str = VERSION, extra: str = "") -> Path:
        """Package a fake `cargo-dylint` that reports `reported`, and a fake `dylint-link`."""
        release = self.root / "target" / TARGET / "release"
        release.mkdir(parents=True)
        for tool, body in (
            ("cargo-dylint", f"#!/bin/sh\n{extra}echo 'cargo-dylint {reported}'\n"),
            ("dylint-link", "#!/bin/sh\nexit 0\n"),
        ):
            binary = release / tool
            binary.write_text(body)
            binary.chmod(0o755)
        dist = self.root / "dist"
        subprocess.run(
            [
                sys.executable,
                "-I",
                str(PACKAGE),
                TARGET,
                VERSION,
                str(self.root / "target"),
                str(dist),
            ],
            env={**os.environ, "SOURCE_DATE_EPOCH": "1700000000"},
            check=True,
            capture_output=True,
        )
        return dist

    def smoke(
        self, *args: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(SMOKE), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_valid_archives_pass(self) -> None:
        result = self.smoke(TARGET, VERSION, str(self.build()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("smoke ok", result.stdout)

    def test_a_checksum_that_does_not_match_fails(self) -> None:
        dist = self.build()
        sidecar = dist / f"cargo-dylint-{TARGET}-v{VERSION}.tgz.sha256"
        sidecar.write_text(f"{'0' * 64}  {sidecar.name.removesuffix('.sha256')}\n")
        result = self.smoke(TARGET, VERSION, str(dist))
        self.assertEqual(result.returncode, 1)
        self.assertIn("checksum mismatch", result.stderr)

    def test_an_archive_without_the_binary_fails(self) -> None:
        dist = self.build()
        # Replace the archive and its sidecar with a consistent one that holds no binary.
        archive = dist / f"dylint-link-{TARGET}-v{VERSION}.tgz"
        with tarfile.open(archive, "w:gz") as tar:
            info = tarfile.TarInfo(f"dylint-link-{TARGET}-v{VERSION}/README")
            tar.addfile(info)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (dist / f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n")
        result = self.smoke(TARGET, VERSION, str(dist))
        self.assertEqual(result.returncode, 1)
        self.assertIn("lacks", result.stderr)

    def test_a_binary_reporting_another_version_fails(self) -> None:
        result = self.smoke(TARGET, VERSION, str(self.build(reported="9.9.9")))
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected", result.stderr)

    def test_a_binary_embedding_the_build_directory_fails(self) -> None:
        # The smoke check runs from the build directory in CI, so that directory must not leak.
        dist = self.build(extra=f"# built in {self.root}\n")
        result = self.smoke(TARGET, VERSION, str(dist), cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("embeds builder paths", result.stderr)

    def test_a_clean_binary_reports_zero_builder_paths(self) -> None:
        result = self.smoke(TARGET, VERSION, str(self.build()), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 builder path occurrences", result.stdout)

    def test_wrong_arguments_are_a_usage_error(self) -> None:
        self.assertEqual(self.smoke(TARGET).returncode, 2)


if __name__ == "__main__":
    unittest.main()
