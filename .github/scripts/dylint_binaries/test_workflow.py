"""Tests for plan.sh and versions.sh, the logic the Dylint binaries workflow runs inline.

python3 -I .github/scripts/dylint_binaries/test_workflow.py

The scripts are bash, so these tests run on POSIX hosts only.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = HERE / "plan.sh"
VERSIONS = HERE / "versions.sh"


def manifest(version: str | None) -> str:
    """Return the text of a `Cargo.toml` declaring the given package version, or none."""
    body = '[package]\nname = "x"\n'
    return body if version is None else body + f'version = "{version}"\n'


@unittest.skipIf(os.name == "nt", "the scripts are bash")
class PlanTest(unittest.TestCase):
    """Check which ref the workflow builds and whether it publishes, for each event route."""

    def setUp(self) -> None:
        """Create a scratch directory holding the file standing in for `GITHUB_OUTPUT`."""
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name) / "output"

    def tearDown(self) -> None:
        """Remove the scratch directory."""
        self.tmp.cleanup()

    def plan(
        self, **env: str
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        """Run `plan.sh` with only the given workflow variables set.

        Parameters
        ----------
        **env : str
            Values for EVENT, DRY_RUN, INPUT_TAG, REF_NAME and SHA.

        Returns
        -------
        tuple[subprocess.CompletedProcess[str], dict[str, str]]
            The finished process, and the `key=value` lines it wrote to `GITHUB_OUTPUT`.
        """
        self.output.write_text("")
        result = subprocess.run(
            ["bash", str(PLAN)],
            env={
                "PATH": os.environ["PATH"],
                "GITHUB_OUTPUT": str(self.output),
                "SHA": "f" * 40,
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        pairs = (line.partition("=") for line in self.output.read_text().splitlines())
        return result, {key: value for key, _, value in pairs}

    def test_a_pushed_tag_is_built_and_published(self) -> None:
        """Build the pushed tag by name and publish it."""
        result, out = self.plan(EVENT="push", REF_NAME="binaries-v6.6.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            out, {"ref": "binaries-v6.6.0", "tag": "binaries-v6.6.0", "publish": "true"}
        )

    def test_a_pull_request_is_a_dry_run_of_the_commit(self) -> None:
        """Build the commit and publish nothing, whatever the dispatch inputs say."""
        result, out = self.plan(
            EVENT="pull_request", DRY_RUN="", INPUT_TAG="binaries-v1"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(out, {"ref": "f" * 40, "tag": "", "publish": "false"})

    def test_a_dispatch_with_dry_run_publishes_nothing(self) -> None:
        """Build the commit and publish nothing, even when a tag is named."""
        result, out = self.plan(
            EVENT="workflow_dispatch", DRY_RUN="true", INPUT_TAG="binaries-v6.6.0"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(out, {"ref": "f" * 40, "tag": "", "publish": "false"})

    def test_a_dispatch_without_dry_run_publishes_the_named_tag(self) -> None:
        """Build and publish the existing tag the maintainer named."""
        result, out = self.plan(
            EVENT="workflow_dispatch", DRY_RUN="false", INPUT_TAG="binaries-v6.6.0"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            out, {"ref": "binaries-v6.6.0", "tag": "binaries-v6.6.0", "publish": "true"}
        )

    def test_a_publishing_dispatch_needs_a_binaries_tag(self) -> None:
        """Refuse to publish a tag that is not `binaries-v*`, such as upstream's `v*`."""
        for tag in ("v6.6.0", "", "main"):
            with self.subTest(tag=tag):
                result, out = self.plan(
                    EVENT="workflow_dispatch", DRY_RUN="false", INPUT_TAG=tag
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("tag must match binaries-v*", result.stdout)
                self.assertEqual(out, {})


@unittest.skipIf(os.name == "nt", "the scripts are bash")
class VersionsTest(unittest.TestCase):
    """Check that the two tools must agree on one release version."""

    def setUp(self) -> None:
        """Create a scratch repository root holding the file standing in for `GITHUB_OUTPUT`."""
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.output = self.root / "output"

    def tearDown(self) -> None:
        """Remove the scratch directory."""
        self.tmp.cleanup()

    def versions(
        self, cargo_dylint: str | None, dylint_link: str | None
    ) -> subprocess.CompletedProcess[str]:
        """Run `versions.sh` in a root whose two manifests declare the given versions.

        Parameters
        ----------
        cargo_dylint : str | None
            Version in `cargo-dylint/Cargo.toml`, or none.
        dylint_link : str | None
            Version in `dylint-link/Cargo.toml`, or none.

        Returns
        -------
        subprocess.CompletedProcess[str]
            The finished process.
        """
        for crate, version in (
            ("cargo-dylint", cargo_dylint),
            ("dylint-link", dylint_link),
        ):
            (self.root / crate).mkdir(exist_ok=True)
            (self.root / crate / "Cargo.toml").write_text(manifest(version))
        self.output.write_text("")
        return subprocess.run(
            ["bash", str(VERSIONS)],
            cwd=self.root,
            env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(self.output)},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_matching_versions_are_reported_with_the_toolchain(self) -> None:
        """Report the shared version and the pinned toolchain, without whitespace."""
        result = self.versions("6.6.0", "6.6.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        toolchain = (HERE / "toolchain").read_text().strip()
        self.assertEqual(
            self.output.read_text().splitlines(),
            ["version=6.6.0", f"toolchain={toolchain}"],
        )

    def test_differing_versions_fail(self) -> None:
        """Fail when the two tools declare different versions."""
        result = self.versions("6.6.0", "6.5.0")
        self.assertEqual(result.returncode, 1)
        self.assertIn("versions differ", result.stdout)
        self.assertEqual(self.output.read_text(), "")

    def test_a_missing_version_fails(self) -> None:
        """Fail when neither manifest declares a version, rather than matching two empty ones."""
        result = self.versions(None, None)
        self.assertEqual(result.returncode, 1)
        self.assertIn("versions differ", result.stdout)


if __name__ == "__main__":
    unittest.main()
