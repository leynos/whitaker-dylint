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
from pathlib import Path


def builder_paths(binary: Path) -> dict[str, int]:
    """Count the builder's own paths embedded in a binary.

    The checkout and the Cargo home live under the working directory and the home directory, so
    any occurrence means a path leaked past `--remap-path-prefix` (or its C compiler equivalent)
    and the binary depends on where it was built.

    Parameters
    ----------
    binary : Path
        The extracted binary to scan.

    Returns
    -------
    dict[str, int]
        Each forbidden path that occurs in the binary, with its number of occurrences; empty when
        the binary is clean.
    """
    data = binary.read_bytes()
    found: dict[str, int] = {}
    for root in (Path.cwd(), Path.home()):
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


def main(argv: list[str]) -> int:
    """Check the packaged archives of one target.

    Parameters
    ----------
    argv : list[str]
        Command line: program name, target triple, version, directory holding the archives.

    Returns
    -------
    int
        0 if every archive verifies, extracts to the expected layout and `cargo-dylint` reports the
        expected version and no builder path is embedded; 1 on a checksum mismatch, a missing
        binary, an embedded builder path or a version mismatch; 2 on a
        usage error.
    """
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    target, version, dist = argv[1], argv[2], Path(argv[3])
    windows = "windows" in target
    suffix = ".exe" if windows else ""
    with tempfile.TemporaryDirectory() as scratch:
        for tool in ("cargo-dylint", "dylint-link"):
            stem = f"{tool}-{target}-v{version}"
            archive = dist / f"{stem}.{'zip' if windows else 'tgz'}"
            digest, _, name = (
                (dist / f"{archive.name}.sha256")
                .read_text(encoding="utf-8")
                .strip()
                .partition("  ")
            )
            actual = hashlib.sha256(archive.read_bytes()).hexdigest()
            if name != archive.name or digest != actual:
                print(
                    f"smoke.py: checksum mismatch for {archive.name}", file=sys.stderr
                )
                return 1
            dest = Path(scratch) / tool
            dest.mkdir()
            if windows:
                with zipfile.ZipFile(archive) as zf:
                    zf.extractall(dest)
            else:
                with tarfile.open(archive) as tar:
                    tar.extractall(dest, filter="data")
            binary = dest / stem / f"{tool}{suffix}"
            if not binary.is_file():
                print(
                    f"smoke.py: {archive.name} lacks {stem}/{binary.name}",
                    file=sys.stderr,
                )
                return 1
            leaks = builder_paths(binary)
            print(f"{binary.name}: {sum(leaks.values())} builder path occurrences")
            if leaks:
                print(
                    f"smoke.py: {archive.name} embeds builder paths: {leaks}",
                    file=sys.stderr,
                )
                return 1
            if tool == "cargo-dylint":
                out = subprocess.run(
                    [str(binary), "dylint", "--version"],
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
                if out.split()[-1] != version:
                    print(
                        f"smoke.py: {archive.name} reports {out!r}, expected {version}",
                        file=sys.stderr,
                    )
                    return 1
                print(out.strip())
    print("smoke ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
