#!/usr/bin/env python3
"""Assemble and publish an immutable Dylint binaries release.

    release.py assemble DIST TAG COMMIT TOOLCHAIN
    release.py publish  DIST TAG COMMIT REPO

`assemble` checks every archive against its `.sha256` sidecar, then writes `SHA256SUMS` (all assets,
sorted) and `manifest.json` into DIST. `publish` creates the release as a draft, uploads and
re-verifies every asset against GitHub's recorded digest, and only then publishes it. A release is
never modified once published: if it already exists, every local asset must be present with the
identical digest, and nothing is uploaded, replaced or deleted. Any difference is an error.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ARCHIVE = re.compile(
    r"^(?P<tool>cargo-dylint|dylint-link)-(?P<target>.+)-v(?P<version>[0-9][^/]*)\.(?:tgz|zip)$"
)
GENERATED = ("SHA256SUMS", "manifest.json")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archives(dist: Path) -> list[Path]:
    found = sorted(p for p in dist.iterdir() if ARCHIVE.match(p.name))
    if not found:
        raise SystemExit(f"release.py: no archives in {dist}")
    return found


def assemble(dist: Path, tag: str, commit: str, toolchain: str) -> None:
    entries = []
    for archive in archives(dist):
        sidecar = dist / f"{archive.name}.sha256"
        if not sidecar.is_file():
            raise SystemExit(f"release.py: missing {sidecar.name}")
        digest, _, name = sidecar.read_text(encoding="utf-8").strip().partition("  ")
        if name != archive.name or digest != sha256(archive):
            raise SystemExit(
                f"release.py: {sidecar.name} does not match {archive.name}"
            )
        match = ARCHIVE.match(archive.name)
        assert match is not None
        entries.append(
            {
                "name": archive.name,
                "sha256": digest,
                "size": archive.stat().st_size,
                "tool": match["tool"],
                "target": match["target"],
                "version": match["version"],
            }
        )
    names = sorted(
        p.name for p in dist.iterdir() if p.name not in GENERATED and p.is_file()
    )
    sums = "".join(f"{sha256(dist / n)}  {n}\n" for n in names)
    (dist / "SHA256SUMS").write_text(sums, encoding="utf-8")
    manifest = {
        "schema": 1,
        "tag": tag,
        "source_commit": commit,
        "toolchain": toolchain,
        "assets": entries,
    }
    (dist / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"assembled {len(entries)} archives; {len(names)} files in SHA256SUMS")


def gh(*args: str) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True
    ).stdout


def release_assets(repo: str, tag: str) -> tuple[dict[str, str], bool] | None:
    """Return ({asset name: sha256}, is_draft) for the tag, or None if there is no such release."""
    probe = subprocess.run(
        ["gh", "api", f"repos/{repo}/releases/tags/{tag}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0:
        if "Not Found" in probe.stdout + probe.stderr:
            return None
        raise SystemExit(
            f"release.py: cannot read release {tag}: {probe.stderr.strip()}"
        )
    data = json.loads(probe.stdout)
    digests = {
        a["name"]: str(a.get("digest") or "").removeprefix("sha256:")
        for a in data["assets"]
    }
    return digests, bool(data["draft"])


def publish(dist: Path, tag: str, commit: str, repo: str) -> None:
    local = {p.name: sha256(p) for p in sorted(dist.iterdir()) if p.is_file()}
    existing = release_assets(repo, tag)
    if existing is None:
        notes = (
            f"Prebuilt `cargo-dylint` and `dylint-link` built from {commit}. Verify downloads "
            "against `SHA256SUMS`; `manifest.json` records the source commit and host toolchain."
        )
        gh(
            "release",
            "create",
            tag,
            "--repo",
            repo,
            "--draft",
            "--verify-tag",
            "--title",
            tag,
            "--notes",
            notes,
        )
        remote: dict[str, str] = {}
    else:
        remote, is_draft = existing
        changed = sorted(n for n in set(local) & set(remote) if local[n] != remote[n])
        extra = sorted(set(remote) - set(local))
        if not is_draft:
            if remote == local:
                print(f"{tag} already published with identical assets; nothing to do")
                return
            raise SystemExit(
                f"release.py: {tag} is published and differs from this build (missing "
                f"{sorted(set(local) - set(remote))}, unexpected {extra}, changed {changed}); "
                "refusing to modify it"
            )
        # A draft left by an interrupted run was never visible to consumers, so it may be
        # completed, but an asset already in it must match byte for byte.
        if changed or extra:
            raise SystemExit(
                f"release.py: draft {tag} conflicts with this build (changed {changed}, unexpected {extra})"
            )
    for name in local:
        if name not in remote:
            gh("release", "upload", tag, "--repo", repo, str(dist / name))
    uploaded = release_assets(repo, tag)
    assert uploaded is not None
    if uploaded[0] != local:
        raise SystemExit(
            f"release.py: assets of draft {tag} do not match the build; leaving it a draft"
        )
    gh("release", "edit", tag, "--repo", repo, "--draft=false")
    print(f"published {tag} with {len(local)} assets")


def main(argv: list[str]) -> int:
    if len(argv) == 6 and argv[1] == "assemble":
        assemble(Path(argv[2]), argv[3], argv[4], argv[5])
    elif len(argv) == 6 and argv[1] == "publish":
        publish(Path(argv[2]), argv[3], argv[4], argv[5])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
