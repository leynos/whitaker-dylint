#!/usr/bin/env python3
"""Check packaged archives the way a consumer would, on a host that can run them.

Usage: smoke.py TARGET VERSION DIST

Verifies each archive against its `.sha256` sidecar, extracts it into a fresh directory, checks the
member layout, checks that the binary embeds neither the working directory nor the home directory of
the machine running the check (the build machine, in CI), and runs `cargo-dylint dylint --version`,
which must report VERSION.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path


class SmokeError(Exception):
    """A packaged archive failed a consumer-side check."""


def builder_roots() -> list[Path]:
    """Return the paths of the machine running the check that a binary must not embed.

    This is the process boundary: the working directory (the checkout) and the home directory
    (the Cargo home), read once here so the checks below take them as parameters.

    Returns
    -------
    list[Path]
        The working directory and the home directory.
    """
    return [Path.cwd(), Path.home()]


def builder_paths(binary: Path, roots: Iterable[Path]) -> dict[str, int]:
    """Count the builder's own paths embedded in a binary.

    The checkout and the Cargo home live under the working directory and the home directory, so
    any occurrence means a path leaked past `--remap-path-prefix` (or its C compiler equivalent)
    and the binary depends on where it was built. Each root is searched as written, with its
    separators swapped, and in UTF-8 and UTF-16-LE.

    Parameters
    ----------
    binary : Path
        The extracted binary to scan.
    roots : Iterable[Path]
        The forbidden paths. Paths shorter than four characters are ignored, as they would match
        unrelated bytes.

    Returns
    -------
    dict[str, int]
        Each forbidden path that occurs in the binary, with its number of occurrences; empty when
        the binary is clean.
    """
    data = binary.read_bytes()
    found: dict[str, int] = {}
    for root in roots:
        text = str(root)
        if len(text) < 4:
            continue
        for form in {text, text.replace("\\", "/"), text.replace("/", "\\")}:
            count = data.count(form.encode("utf-8")) + data.count(
                form.encode("utf-16-le")
            )
            if count:
                found[form] = count
    return found


def verify_sidecar(archive: Path, sidecar: Path) -> None:
    """Check an archive against its `sha256sum`-format sidecar.

    Parameters
    ----------
    archive : Path
        The archive to hash.
    sidecar : Path
        The `<hex>  <name>` file that should describe the archive.

    Raises
    ------
    SmokeError
        If the sidecar names another file or records another digest.
    """
    digest, _, name = sidecar.read_text(encoding="utf-8").strip().partition("  ")
    actual = hashlib.sha256(archive.read_bytes()).hexdigest()
    if name != archive.name or digest != actual:
        raise SmokeError(f"checksum mismatch for {archive.name}")


def extract(archive: Path, dest: Path, *, windows: bool) -> None:
    """Extract an archive into a directory.

    Parameters
    ----------
    archive : Path
        A `.zip` (Windows) or `.tgz` archive.
    dest : Path
        An existing directory to extract into.
    windows : bool
        Whether the archive is a zip rather than a gzip-compressed tar.
    """
    if windows:
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    else:
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")


def check_layout(dest: Path, stem: str, binary_name: str, archive_name: str) -> Path:
    """Locate the binary an archive should hold.

    Parameters
    ----------
    dest : Path
        The directory the archive was extracted into.
    stem : str
        The archive's top-level directory name.
    binary_name : str
        The binary's file name, including any `.exe`.
    archive_name : str
        The archive's file name, for the error message.

    Returns
    -------
    Path
        The extracted binary.

    Raises
    ------
    SmokeError
        If the binary is not where the layout says it should be.
    """
    binary = dest / stem / binary_name
    if not binary.is_file():
        raise SmokeError(f"{archive_name} lacks {stem}/{binary_name}")
    return binary


def scan_builder_paths(binary: Path, roots: Iterable[Path], archive_name: str) -> None:
    """Fail if a binary embeds any builder path, reporting the count either way.

    Parameters
    ----------
    binary : Path
        The extracted binary.
    roots : Iterable[Path]
        The forbidden paths, as for `builder_paths`.
    archive_name : str
        The archive's file name, for the error message.

    Raises
    ------
    SmokeError
        If any forbidden path occurs in the binary.
    """
    leaks = builder_paths(binary, roots)
    print(f"{binary.name}: {sum(leaks.values())} builder path occurrences")
    if leaks:
        raise SmokeError(f"{archive_name} embeds builder paths: {leaks}")


def run_version(binary: Path) -> str:
    """Run `<binary> dylint --version` and return its output.

    Parameters
    ----------
    binary : Path
        The `cargo-dylint` binary.

    Returns
    -------
    str
        Standard output of the command.
    """
    return subprocess.run(
        [str(binary), "dylint", "--version"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def check_version(
    binary: Path,
    version: str,
    archive_name: str,
    runner: Callable[[Path], str] = run_version,
) -> str:
    """Check that `cargo-dylint` reports the expected version.

    Parameters
    ----------
    binary : Path
        The `cargo-dylint` binary.
    version : str
        The version it must report as the last word of its output.
    archive_name : str
        The archive's file name, for the error message.
    runner : Callable[[Path], str]
        Runs the binary and returns its output; replace it to test without a subprocess.

    Returns
    -------
    str
        The reported version line.

    Raises
    ------
    SmokeError
        If the last word of the output is not `version`.
    """
    out = runner(binary)
    if out.split()[-1:] != [version]:
        raise SmokeError(f"{archive_name} reports {out!r}, expected {version}")
    return out.strip()


def check_tool(
    tool: str,
    target: str,
    version: str,
    dist: Path,
    scratch: Path,
    roots: Iterable[Path],
) -> None:
    """Run every consumer-side check on one tool's archive.

    Parameters
    ----------
    tool : str
        `cargo-dylint` or `dylint-link`.
    target : str
        The target triple.
    version : str
        The expected release version.
    dist : Path
        The directory holding the archive and its sidecar.
    scratch : Path
        A directory to extract into.
    roots : Iterable[Path]
        The forbidden builder paths.

    Raises
    ------
    SmokeError
        If any check fails.
    """
    windows = "windows" in target
    stem = f"{tool}-{target}-v{version}"
    archive = dist / f"{stem}.{'zip' if windows else 'tgz'}"
    verify_sidecar(archive, dist / f"{archive.name}.sha256")
    dest = scratch / tool
    dest.mkdir()
    extract(archive, dest, windows=windows)
    binary = check_layout(dest, stem, tool + (".exe" if windows else ""), archive.name)
    scan_builder_paths(binary, roots, archive.name)
    if tool == "cargo-dylint":
        print(check_version(binary, version, archive.name))


def main(argv: list[str]) -> int:
    """Check the packaged archives of one target.

    Parameters
    ----------
    argv : list[str]
        Command line: program name, target triple, version, directory holding the archives.

    Returns
    -------
    int
        0 if every archive verifies, extracts to the expected layout, embeds no builder path and
        `cargo-dylint` reports the expected version; 1 on any failed check; 2 on a usage error.
    """
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    target, version, dist = argv[1], argv[2], Path(argv[3])
    roots = builder_roots()
    try:
        with tempfile.TemporaryDirectory() as scratch:
            for tool in ("cargo-dylint", "dylint-link"):
                check_tool(tool, target, version, dist, Path(scratch), roots)
    except SmokeError as error:
        print(f"smoke.py: {error}", file=sys.stderr)
        return 1
    print("smoke ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
