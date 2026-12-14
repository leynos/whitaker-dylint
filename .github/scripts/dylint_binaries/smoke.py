#!/usr/bin/env python3
"""Check packaged archives the way a consumer would, on a host that can run them.

Usage: smoke.py TARGET VERSION DIST

Verifies each archive against its `.sha256` sidecar, extracts it into a fresh directory, checks the
member layout, and runs `cargo-dylint dylint --version`, which must report VERSION.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path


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
        expected version; 1 on a checksum mismatch, a missing binary or a version mismatch; 2 on a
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
