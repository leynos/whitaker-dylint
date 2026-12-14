#!/usr/bin/env python3
"""Assemble and publish an immutable Dylint binaries release.

    release.py assemble DIST TAG COMMIT TOOLCHAIN
    release.py publish  DIST TAG COMMIT REPO

`assemble` checks every archive against its `.sha256` sidecar, then writes `SHA256SUMS` (all assets,
sorted) and `manifest.json` into DIST. `publish` creates the release as a draft, uploads and
re-verifies every asset against GitHub's recorded digest, and only then publishes it. A release is
never modified once published: if it already exists, every local asset must be present with the
identical digest, and nothing is uploaded, replaced or deleted. Any difference is an error.

The module is split so that each part has one reason to change: `plan` decides what to do from the
local and remote digests and touches nothing; `release_assets` reads the remote state; `publish`
carries out a plan. `gh` is passed in, so callers and tests can substitute it.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ARCHIVE = re.compile(
    r"^(?P<tool>cargo-dylint|dylint-link)-(?P<target>.+)-v(?P<version>[0-9][^/]*)\.(?:tgz|zip)$"
)
GENERATED = ("SHA256SUMS", "manifest.json")

#: Runs `gh` with the given arguments and returns its standard output.
Gh = Callable[..., str]


class ReleaseError(Exception):
    """A release cannot be assembled or published safely; the message says why."""


def sha256(path: Path) -> str:
    """Return the SHA-256 digest of a file.

    Parameters
    ----------
    path : Path
        File to hash.

    Returns
    -------
    str
        Lowercase hexadecimal digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archives(dist: Path) -> list[Path]:
    """List the release archives in a directory.

    Parameters
    ----------
    dist : Path
        Directory holding the archives and their sidecars.

    Returns
    -------
    list[Path]
        Archives whose names match the `<tool>-<target>-v<version>` scheme, sorted by name.

    Raises
    ------
    ReleaseError
        If the directory holds no archive.
    """
    found = sorted(p for p in dist.iterdir() if ARCHIVE.match(p.name))
    if not found:
        raise ReleaseError(f"no archives in {dist}")
    return found


def assemble(dist: Path, tag: str, commit: str, toolchain: str) -> None:
    """Verify the archives and write `SHA256SUMS` and `manifest.json` beside them.

    Parameters
    ----------
    dist : Path
        Directory holding every archive and its `.sha256` sidecar.
    tag : str
        Release tag, recorded in the manifest.
    commit : str
        Source commit, recorded in the manifest.
    toolchain : str
        Host toolchain, recorded in the manifest.

    Raises
    ------
    ReleaseError
        If a sidecar is missing or does not match its archive. Nothing is written in that case.
    """
    entries = []
    for archive in archives(dist):
        sidecar = dist / f"{archive.name}.sha256"
        if not sidecar.is_file():
            raise ReleaseError(f"missing {sidecar.name}")
        digest, _, name = sidecar.read_text(encoding="utf-8").strip().partition("  ")
        if name != archive.name or digest != sha256(archive):
            raise ReleaseError(f"{sidecar.name} does not match {archive.name}")
        match = ARCHIVE.match(archive.name)
        if (
            match is None
        ):  # pragma: no cover - `archives` has already matched every name
            raise ReleaseError(
                f"{archive.name} does not match the archive naming scheme"
            )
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
    """Run the GitHub CLI and return its standard output.

    Parameters
    ----------
    *args : str
        Arguments to `gh`.

    Returns
    -------
    str
        Standard output.

    Raises
    ------
    ReleaseError
        If `gh` cannot be run or exits non-zero; the message carries its standard error.
    """
    try:
        result = subprocess.run(
            ["gh", *args], check=True, capture_output=True, text=True
        )
    except (OSError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", None) or str(error)
        raise ReleaseError(
            f"`gh {' '.join(args[:2])}` failed: {detail.strip()}"
        ) from error
    return result.stdout


@dataclass(frozen=True)
class Remote:
    """The state of a release on GitHub.

    Attributes
    ----------
    assets : dict[str, str]
        SHA-256 digest GitHub recorded for each asset, by name.
    draft : bool
        Whether the release is still a draft.
    """

    assets: dict[str, str]
    draft: bool


def release_assets(repo: str, tag: str, run: Gh = gh) -> Remote | None:
    """Read the release for a tag, including a draft. This never changes anything.

    GitHub's by-tag endpoint returns only published releases, so this reads the release list, which
    includes drafts for callers with push access.

    Parameters
    ----------
    repo : str
        `owner/name` of the repository.
    tag : str
        Release tag.
    run : Gh
        Runs `gh`; defaults to the real CLI.

    Returns
    -------
    Remote | None
        The release's state, or None when no release carries the tag.

    Raises
    ------
    ReleaseError
        If the tag is malformed, `gh` fails, or more than one release carries the tag.
    """
    if not re.fullmatch(r"[A-Za-z0-9._-]+", tag):
        raise ReleaseError(f"unusable tag {tag!r}")
    pages = json.loads(
        run("api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100")
    )
    matches = [r for page in pages for r in page if r["tag_name"] == tag]
    if len(matches) > 1:
        raise ReleaseError(
            f"{len(matches)} releases carry the tag {tag}; refusing to choose"
        )
    if not matches:
        return None
    release = matches[0]
    digests = {
        a["name"]: str(a.get("digest") or "").removeprefix("sha256:")
        for a in release["assets"]
    }
    return Remote(digests, bool(release["draft"]))


@dataclass(frozen=True)
class Plan:
    """What `publish` should do.

    Attributes
    ----------
    action : str
        `create` (no release yet), `complete` (finish a draft), `noop` (already published and
        identical) or `refuse`.
    uploads : tuple[str, ...]
        Names of the assets to upload, in order.
    reason : str
        Why the plan refuses; empty otherwise.
    """

    action: str
    uploads: tuple[str, ...] = ()
    reason: str = ""


def plan(local: dict[str, str], remote: Remote | None) -> Plan:
    """Decide what to do. A pure function of the local and remote digests.

    Parameters
    ----------
    local : dict[str, str]
        SHA-256 digest of each local asset, by name.
    remote : Remote | None
        The release as GitHub has it, or None if there is none.

    Returns
    -------
    Plan
        `create` uploads everything. A draft is completed by uploading what it lacks, provided
        everything it holds is identical. A published release is left alone when identical.
        Anything else is refused, because a published release is never modified.
    """
    if remote is None:
        return Plan("create", tuple(local))
    changed = sorted(
        n for n in set(local) & set(remote.assets) if local[n] != remote.assets[n]
    )
    extra = sorted(set(remote.assets) - set(local))
    missing = sorted(set(local) - set(remote.assets))
    if not remote.draft:
        if not changed and not extra and not missing:
            return Plan("noop")
        return Plan(
            "refuse",
            reason=(
                f"is published and differs from this build (missing {missing}, "
                f"unexpected {extra}, changed {changed}); refusing to modify it"
            ),
        )
    # A draft left by an interrupted run was never visible to consumers, so it may be completed,
    # but an asset already in it must match byte for byte.
    if changed or extra:
        return Plan(
            "refuse",
            reason=f"draft conflicts with this build (changed {changed}, unexpected {extra})",
        )
    return Plan("complete", tuple(missing))


def publish(dist: Path, tag: str, commit: str, repo: str, run: Gh = gh) -> None:
    """Carry out the plan for a directory of assets.

    A new release is created as a draft, filled, verified against the digests GitHub records, and
    only then published. Nothing is ever deleted or overwritten.

    Parameters
    ----------
    dist : Path
        Directory holding every asset, including `SHA256SUMS` and `manifest.json`.
    tag : str
        Existing git tag to release.
    commit : str
        Source commit, named in the release notes.
    repo : str
        `owner/name` of the repository.
    run : Gh
        Runs `gh`; defaults to the real CLI.

    Raises
    ------
    ReleaseError
        If the plan refuses, or the digests GitHub records after upload do not match the build. The
        release is left as a draft in that case.
    """
    local = {p.name: sha256(p) for p in sorted(dist.iterdir()) if p.is_file()}
    decision = plan(local, release_assets(repo, tag, run))
    if decision.action == "refuse":
        raise ReleaseError(f"{tag} {decision.reason}")
    if decision.action == "noop":
        print(f"{tag} already published with identical assets; nothing to do")
        return
    if decision.action == "create":
        notes = (
            f"Prebuilt `cargo-dylint` and `dylint-link` built from {commit}. Verify downloads "
            "against `SHA256SUMS`; `manifest.json` records the source commit and host toolchain."
        )
        run(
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
    for name in decision.uploads:
        run("release", "upload", tag, "--repo", repo, str(dist / name))
    uploaded = release_assets(repo, tag, run)
    if uploaded is None or uploaded.assets != local:
        raise ReleaseError(
            f"assets of draft {tag} do not match the build; leaving it a draft"
        )
    run("release", "edit", tag, "--repo", repo, "--draft=false")
    print(f"published {tag} with {len(local)} assets")


def main(argv: list[str]) -> int:
    """Run the `assemble` or `publish` command.

    Parameters
    ----------
    argv : list[str]
        Command line, including the program name.

    Returns
    -------
    int
        0 on success, 1 when the release cannot be assembled or published safely, 2 on a usage
        error.
    """
    try:
        if len(argv) == 6 and argv[1] == "assemble":
            assemble(Path(argv[2]), argv[3], argv[4], argv[5])
        elif len(argv) == 6 and argv[1] == "publish":
            publish(Path(argv[2]), argv[3], argv[4], argv[5])
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except ReleaseError as error:
        print(f"release.py: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
