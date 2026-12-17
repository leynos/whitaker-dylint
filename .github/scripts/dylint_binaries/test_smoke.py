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
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import smoke

SMOKE = HERE / "smoke.py"
PACKAGE = HERE / "package.py"
TARGET = "x86_64-unknown-linux-gnu"
VERSION = "6.6.0"


@unittest.skipIf(os.name == "nt", "the fake binary is a shell script")
class SmokeTest(unittest.TestCase):
    """Run `smoke.py` against archives built by `package.py` from fake binaries."""

    def setUp(self) -> None:
        """Create a scratch directory for the packaged fake binaries."""
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        """Remove the scratch directory."""
        self.tmp.cleanup()

    def build(self, reported: str = VERSION, plant: bytes = b"") -> Path:
        """Package a fake `cargo-dylint` and a fake `dylint-link`.

        Parameters
        ----------
        reported : str
            The version the fake `cargo-dylint` prints.
        plant : bytes
            Bytes appended to the fake `cargo-dylint` after its `exit 0`, so they sit in the
            binary without being run.

        Returns
        -------
        Path
            The directory holding the archives and their sidecars.
        """
        release = self.root / "target" / TARGET / "release"
        release.mkdir(parents=True)
        for tool, body in (
            (
                "cargo-dylint",
                f"#!/bin/sh\necho 'cargo-dylint {reported}'\nexit 0\n".encode() + plant,
            ),
            ("dylint-link", b"#!/bin/sh\nexit 0\n"),
        ):
            binary = release / tool
            binary.write_bytes(body)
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
        self, *args: str, cwd: Path | None = None, home: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run `smoke.py` as a subprocess.

        Parameters
        ----------
        *args : str
            Command-line arguments after the script name.
        cwd : Path | None
            Working directory, which `smoke.py` treats as a forbidden builder path.
        home : Path | None
            Home directory, which `smoke.py` also treats as forbidden; the real one if omitted.

        Returns
        -------
        subprocess.CompletedProcess[str]
            The finished process, with captured text output.
        """
        env = dict(os.environ)
        if home is not None:
            env["HOME"] = str(home)
        return subprocess.run(
            [sys.executable, "-I", str(SMOKE), *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_valid_archives_pass(self) -> None:
        """Pass well-formed archives."""
        result = self.smoke(TARGET, VERSION, str(self.build()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("smoke ok", result.stdout)

    def test_a_checksum_that_does_not_match_fails(self) -> None:
        """Fail when a sidecar records another digest."""
        dist = self.build()
        sidecar = dist / f"cargo-dylint-{TARGET}-v{VERSION}.tgz.sha256"
        sidecar.write_text(f"{'0' * 64}  {sidecar.with_suffix('').name}\n")
        result = self.smoke(TARGET, VERSION, str(dist))
        self.assertEqual(result.returncode, 1)
        self.assertIn("checksum mismatch", result.stderr)

    def test_an_archive_without_the_binary_fails(self) -> None:
        """Fail when a consistent archive holds no binary."""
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
        """Fail when `cargo-dylint` reports a different version."""
        result = self.smoke(TARGET, VERSION, str(self.build(reported="9.9.9")))
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected", result.stderr)

    def test_a_binary_embedding_the_build_directory_fails(self) -> None:
        """Fail when the binary embeds the working directory.

        The smoke check runs from the build directory in CI, so that directory must not leak.
        """
        dist = self.build(plant=f"# built in {self.root}\n".encode())
        result = self.smoke(TARGET, VERSION, str(dist), cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("embeds builder paths", result.stderr)

    def test_a_binary_embedding_the_home_directory_fails(self) -> None:
        """Fail when the binary embeds the home directory, the Cargo home's parent."""
        home = self.root / "home"
        home.mkdir()
        dist = self.build(plant=f"# cargo in {home}/.cargo\n".encode())
        result = self.smoke(
            TARGET, VERSION, str(dist), cwd=self.root / "dist", home=home
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("embeds builder paths", result.stderr)

    def test_a_binary_embedding_the_utf16_form_fails(self) -> None:
        """Fail when the binary embeds the build directory as UTF-16-LE, as Windows binaries do."""
        dist = self.build(plant=str(self.root).encode("utf-16-le"))
        result = self.smoke(TARGET, VERSION, str(dist), cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("embeds builder paths", result.stderr)

    def test_a_binary_embedding_the_slash_swapped_form_fails(self) -> None:
        """Fail when the binary embeds the build directory with its separators swapped."""
        swapped = str(self.root).replace("/", "\\")
        dist = self.build(plant=f"# {swapped}\n".encode())
        result = self.smoke(TARGET, VERSION, str(dist), cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("embeds builder paths", result.stderr)

    def test_a_clean_binary_reports_zero_builder_paths(self) -> None:
        """Pass a clean binary and report zero occurrences."""
        result = self.smoke(TARGET, VERSION, str(self.build()), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 builder path occurrences", result.stdout)

    def test_builder_paths_takes_its_roots_as_parameters(self) -> None:
        """Count each form of each root passed in, ignoring roots that are not in the binary."""
        binary = self.root / "bin"
        binary.write_bytes(b"x/opt/build/y" + "/opt/build".encode("utf-16-le"))
        found = smoke.builder_paths(binary, [Path("/opt/build"), Path("/opt/other")])
        self.assertEqual(found, {"/opt/build": 2})
        self.assertEqual(smoke.builder_paths(binary, [Path("/x")]), {})

    def test_the_version_check_accepts_an_injected_runner(self) -> None:
        """Check the version without running a subprocess."""
        binary = Path("cargo-dylint")
        self.assertEqual(
            smoke.check_version(
                binary, VERSION, "a", lambda _: f"cargo-dylint {VERSION}\n"
            ),
            f"cargo-dylint {VERSION}",
        )
        with self.assertRaises(smoke.SmokeError):
            smoke.check_version(binary, VERSION, "a", lambda _: "")
        with self.assertRaises(smoke.SmokeError):
            smoke.check_version(binary, VERSION, "a", lambda _: "cargo-dylint 1.0.0")

    def test_wrong_arguments_are_a_usage_error(self) -> None:
        """Exit 2 when the command line is wrong."""
        self.assertEqual(self.smoke(TARGET).returncode, 2)


if __name__ == "__main__":
    unittest.main()
