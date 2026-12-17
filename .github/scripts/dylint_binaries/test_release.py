"""Tests for release.py, run against a fake `gh` that records its calls.

python3 -I .github/scripts/dylint_binaries/test_release.py
"""

from __future__ import annotations

import hashlib
import importlib
import itertools
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RELEASE = HERE / "release.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
release_module = importlib.import_module("release")

FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
state_path = os.environ["FAKE_GH_STATE"]
state = json.load(open(state_path))
args = sys.argv[1:]
state["calls"].append(args)
json.dump(state, open(state_path, "w"))
repo, tag = os.environ["FAKE_GH_REPO"], os.environ["FAKE_GH_TAG"]
if args[0] == "api" and os.environ.get("FAKE_GH_API_FAILS"):
    print("gh: HTTP 500 (server error)", file=sys.stderr)
    sys.exit(1)
release = state["release"]
if args[:3] == ["api", "--paginate", "--slurp"] and args[3].startswith(f"repos/{repo}/releases?"):
    # The list endpoint includes drafts. One page, holding at most one release.
    print(json.dumps([[] if release is None else [{**release, "tag_name": tag}]]))
elif args[:2] == ["api", f"repos/{repo}/releases/tags/{tag}"]:
    # GitHub's by-tag endpoint never returns a draft.
    if release is None or release["draft"]:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({**release, "tag_name": tag}))
elif args[:2] == ["release", "create"]:
    state["release"] = {"draft": True, "assets": []}
elif args[:2] == ["release", "upload"]:
    data = open(args[-1], "rb").read()
    import hashlib
    name = os.path.basename(args[-1])
    digest = hashlib.sha256(data).hexdigest()
    if name == os.environ.get("FAKE_GH_CORRUPT"):
        digest = "f" * 64
    state["release"]["assets"].append({"name": name, "digest": "sha256:" + digest})
elif args[:2] == ["release", "edit"]:
    state["release"]["draft"] = False
json.dump(state, open(state_path, "w"))
"""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ReleaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.dist = root / "dist"
        self.dist.mkdir()
        self.bin = root / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(FAKE_GH, encoding="utf-8")
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        self.state = root / "state.json"
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_STATE": str(self.state),
            "FAKE_GH_REPO": "o/r",
            "FAKE_GH_TAG": "binaries-v1",
        }
        for tool in ("cargo-dylint", "dylint-link"):
            archive = self.dist / f"{tool}-x86_64-unknown-linux-gnu-v6.6.0.tgz"
            archive.write_bytes(tool.encode())
            (self.dist / f"{archive.name}.sha256").write_text(
                f"{digest(tool.encode())}  {archive.name}\n"
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_release(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(RELEASE), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def assemble(self) -> None:
        result = self.run_release(
            "assemble", str(self.dist), "binaries-v1", "abc", "1.100.1"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def start(self, release: dict | None) -> None:
        self.state.write_text(json.dumps({"calls": [], "release": release}))

    def calls(self) -> list[list[str]]:
        return json.loads(self.state.read_text())["calls"]

    def remote_assets(self) -> list[dict]:
        return [
            {"name": p.name, "digest": f"sha256:{digest(p.read_bytes())}"}
            for p in sorted(self.dist.iterdir())
        ]

    def test_assemble_writes_sums_and_manifest(self) -> None:
        self.assemble()
        sums = (self.dist / "SHA256SUMS").read_text().splitlines()
        expected = [
            f"{digest(p.read_bytes())}  {p.name}"
            for p in sorted(self.dist.iterdir())
            if p.name not in ("SHA256SUMS", "manifest.json")
        ]
        self.assertEqual(sums, expected)
        self.assertEqual(len(sums), 4)
        self.assertNotIn("manifest.json", (self.dist / "SHA256SUMS").read_text())
        manifest = json.loads((self.dist / "manifest.json").read_text())
        self.assertEqual(manifest["source_commit"], "abc")
        self.assertEqual(manifest["toolchain"], "1.100.1")
        self.assertEqual(len(manifest["assets"]), 2)
        for asset in manifest["assets"]:
            sidecar = (self.dist / f"{asset['name']}.sha256").read_text().split()[0]
            self.assertEqual(asset["sha256"], sidecar)
            self.assertEqual(asset["size"], (self.dist / asset["name"]).stat().st_size)
        result = subprocess.run(
            ["sha256sum", "--check", "--quiet", "SHA256SUMS"],
            cwd=self.dist,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_assemble_rejects_a_stale_checksum(self) -> None:
        sidecar = next(self.dist.glob("cargo-dylint*.sha256"))
        sidecar.write_text(f"{'0' * 64}  {sidecar.name.removesuffix('.sha256')}\n")
        result = self.run_release("assemble", str(self.dist), "t", "c", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.dist / "SHA256SUMS").exists())

    def test_new_release_is_drafted_filled_verified_then_published(self) -> None:
        self.assemble()
        self.start(None)
        result = self.run_release(
            "publish", str(self.dist), "binaries-v1", "abc", "o/r"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        verbs = [c[:2] for c in self.calls() if c[0] == "release"]
        self.assertEqual(verbs[0], ["release", "create"])
        self.assertEqual(verbs[-1], ["release", "edit"])
        self.assertIn(
            "--draft", next(c for c in self.calls() if c[:2] == ["release", "create"])
        )
        self.assertEqual(verbs.count(["release", "upload"]), 6)

    def test_published_identical_release_is_left_alone(self) -> None:
        self.assemble()
        self.start({"draft": False, "assets": self.remote_assets()})
        result = self.run_release(
            "publish", str(self.dist), "binaries-v1", "abc", "o/r"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([c for c in self.calls() if c[0] == "release"], [])

    def test_published_release_that_differs_is_never_modified(self) -> None:
        self.assemble()
        assets = self.remote_assets()
        assets[0]["digest"] = "sha256:" + "0" * 64
        self.start({"draft": False, "assets": assets})
        result = self.run_release(
            "publish", str(self.dist), "binaries-v1", "abc", "o/r"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([c for c in self.calls() if c[0] == "release"], [])

    def test_interrupted_draft_is_completed_without_touching_present_assets(
        self,
    ) -> None:
        self.assemble()
        self.start({"draft": True, "assets": self.remote_assets()[:2]})
        result = self.run_release(
            "publish", str(self.dist), "binaries-v1", "abc", "o/r"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        uploads = [c[-1] for c in self.calls() if c[:2] == ["release", "upload"]]
        self.assertEqual(len(uploads), 4)
        self.assertEqual(
            [c[:2] for c in self.calls() if c[0] == "release"][-1], ["release", "edit"]
        )

    def test_draft_with_a_conflicting_asset_stays_a_draft(self) -> None:
        self.assemble()
        assets = self.remote_assets()
        assets[0]["digest"] = "sha256:" + "1" * 64
        self.start({"draft": True, "assets": assets})
        result = self.run_release(
            "publish", str(self.dist), "binaries-v1", "abc", "o/r"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([c for c in self.calls() if c[0] == "release"], [])

    def test_upload_whose_recorded_digest_differs_is_never_published(self) -> None:
        self.assemble()
        self.start(None)
        corrupt = next(self.dist.glob("cargo-dylint*.tgz")).name
        result = self.run_release(
            "publish",
            str(self.dist),
            "binaries-v1",
            "abc",
            "o/r",
            FAKE_GH_CORRUPT=corrupt,
        )
        self.assertNotEqual(result.returncode, 0)
        verbs = [c[:2] for c in self.calls() if c[0] == "release"]
        self.assertNotIn(["release", "edit"], verbs)
        self.assertTrue(json.loads(self.state.read_text())["release"]["draft"])

    def test_the_wrong_arguments_are_a_usage_error(self) -> None:
        """Exit 2 for an unknown subcommand or the wrong number of arguments."""
        for args in ((), ("publish", "dist"), ("delete", "a", "b", "c", "d")):
            with self.subTest(args=args):
                self.assertEqual(self.run_release(*args).returncode, 2)

    def test_a_failing_release_lookup_stops_before_any_change(self) -> None:
        """Stop before any change when the release lookup itself fails.

        The fake `gh` answers every API call with HTTP 500. Publishing must exit 1, show the
        error, and make no `gh release` call, so a failed read is never treated as "no release".
        """
        self.assemble()
        self.start(None)
        result = self.run_release(
            "publish",
            str(self.dist),
            "binaries-v1",
            "abc",
            "o/r",
            FAKE_GH_API_FAILS="1",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("HTTP 500", result.stderr)
        self.assertEqual([c for c in self.calls() if c[0] == "release"], [])

    def test_reading_a_release_changes_nothing(self) -> None:
        """Read a release through the API only.

        `release_assets` is given a recording runner. It must report the draft's assets and make
        no `release` subcommand call, only `api` reads.
        """
        calls: list[tuple[str, ...]] = []

        def run(*args: str) -> str:
            calls.append(args)
            release = {
                "tag_name": "t",
                "draft": True,
                "assets": [{"name": "a", "digest": "sha256:" + "1" * 64}],
            }
            return json.dumps([[release]])

        remote = release_module.release_assets("o/r", "t", run)
        self.assertEqual(remote, release_module.Remote({"a": "1" * 64}, True))
        self.assertEqual([c for c in calls if c[0] == "release"], [])
        self.assertTrue(all(c[0] == "api" for c in calls))

    def test_two_releases_with_one_tag_are_refused(self) -> None:
        """Refuse a tag that two releases share.

        Duplicates make "the release" ambiguous, so `release_assets` raises `ReleaseError`.
        """
        release = {"tag_name": "t", "draft": True, "assets": []}
        with self.assertRaises(release_module.ReleaseError):
            release_module.release_assets(
                "o/r", "t", lambda *_: json.dumps([[release], [release]])
            )

    def test_the_plan_is_a_pure_function_of_the_digests(self) -> None:
        """Choose create, noop, complete or refuse from digests alone.

        Covers a missing release, an identical published one, a differing published one, a draft
        missing an asset, a draft with a conflicting digest, and a draft with an unexpected asset.
        """
        plan, remote_type = release_module.plan, release_module.Remote
        local = {"a": "1", "b": "2"}
        self.assertEqual(plan(local, None), release_module.Plan("create", ("a", "b")))
        self.assertEqual(plan(local, remote_type(local, False)).action, "noop")
        self.assertEqual(plan(local, remote_type({"a": "1"}, False)).action, "refuse")
        self.assertEqual(
            plan(local, remote_type({"a": "1"}, True)),
            release_module.Plan("complete", ("b",)),
        )
        self.assertEqual(plan(local, remote_type({"a": "9"}, True)).action, "refuse")
        self.assertEqual(
            plan(local, remote_type({**local, "z": "3"}, True)).action, "refuse"
        )

    def test_every_release_state_obeys_the_immutability_invariants(self) -> None:
        """Enumerate the whole state space of a three-asset release instead of sampling it.

        Each local asset is absent, present and identical, or present with a different digest; the
        release is a draft or published; and it may hold one asset that this build does not have.
        """
        for name in list(self.dist.iterdir()):
            name.unlink()
        names = ("a.tgz", "b.tgz", "SHA256SUMS")
        for name in names:
            (self.dist / name).write_bytes(name.encode())
        local = {name: digest(name.encode()) for name in names}
        for draft, extra, *states in itertools.product(
            (False, True), (False, True), *[("absent", "same", "other")] * 3
        ):
            with self.subTest(draft=draft, extra=extra, states=states):
                remote = []
                for name, state in zip(names, states, strict=True):
                    if state != "absent":
                        remote.append(
                            {
                                "name": name,
                                "digest": "sha256:"
                                + (local[name] if state == "same" else "0" * 64),
                            }
                        )
                if extra:
                    remote.append(
                        {"name": "unexpected.tgz", "digest": "sha256:" + "2" * 64}
                    )
                self.start({"draft": draft, "assets": remote})
                result = self.run_release(
                    "publish", str(self.dist), "binaries-v1", "abc", "o/r"
                )
                release_calls = [c[:2] for c in self.calls() if c[0] == "release"]
                self.assertNotIn(["release", "delete"], release_calls)
                self.assertFalse(
                    any(
                        c[0] == "release" and c[1].startswith("delete")
                        for c in self.calls()
                    )
                )
                conflicts = extra or "other" in states
                identical = (
                    not extra and "absent" not in states and "other" not in states
                )
                if not draft and identical:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(release_calls, [])
                elif not draft or conflicts:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(release_calls, [])
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    uploads = {
                        Path(c[-1]).name
                        for c in self.calls()
                        if c[:2] == ["release", "upload"]
                    }
                    self.assertEqual(
                        uploads,
                        {
                            n
                            for n, s in zip(names, states, strict=True)
                            if s == "absent"
                        },
                    )
                    self.assertEqual(release_calls[-1], ["release", "edit"])


if __name__ == "__main__":
    unittest.main()
