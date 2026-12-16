#!/usr/bin/env python3
"""Package cargo-dylint and dylint-link as deterministic release archives.

Usage: package.py TARGET VERSION TARGET_DIR OUT_DIR

Writes, for each tool, `<tool>-<target>-v<VERSION>.tgz` (`.zip` for Windows targets) holding
`<tool>-<target>-v<VERSION>/<binary>`, and a `<archive>.sha256` sidecar in `sha256sum` format
(`<hex>  <name>`). The layout and names match the dependency archives Whitaker's installer already
downloads. Archives are byte-for-byte deterministic: sorted members, zeroed owners and timestamps
taken from SOURCE_DATE_EPOCH, and no gzip timestamp.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import os
import sys
import tarfile
import time
import zipfile
from collections.abc import Mapping
from pathlib import Path

TOOLS = ("cargo-dylint", "dylint-link")


def sha256_file(path: Path) -> str:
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
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_tgz(archive: Path, stem: str, binary: Path, epoch: int) -> None:
    """Write a deterministic gzip-compressed tar archive holding one binary.

    Parameters
    ----------
    archive : Path
        Archive to create.
    stem : str
        Name of the top-level directory inside the archive.
    binary : Path
        Binary to store as `<stem>/<binary name>`.
    epoch : int
        Modification time of every member, in seconds since the epoch.
    """
    payload = binary.read_bytes()
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for name, mode, is_dir in (
            (stem, 0o755, True),
            (f"{stem}/{binary.name}", 0o755, False),
        ):
            info = tarfile.TarInfo(name)
            info.mtime = epoch
            info.mode = mode
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            if is_dir:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
    with (
        archive.open("wb") as handle,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=handle, mtime=0, compresslevel=9
        ) as gz,
    ):
        gz.write(raw.getvalue())


def write_zip(archive: Path, stem: str, binary: Path, epoch: int) -> None:
    """Write a deterministic zip archive holding one binary.

    Parameters
    ----------
    archive : Path
        Archive to create.
    stem : str
        Name of the top-level directory inside the archive.
    binary : Path
        Binary to store as `<stem>/<binary name>`.
    epoch : int
        Modification time of the member, in seconds since the epoch, clamped to 1980 or later.
    """
    # ZIP cannot store times before 1980; SOURCE_DATE_EPOCH is far later, but clamp anyway.
    stamp = max(epoch, 315532800)
    date_time = time.gmtime(stamp)[:6]
    info = zipfile.ZipInfo(f"{stem}/{binary.name}", date_time=date_time)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o755 << 16
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(info, binary.read_bytes(), compresslevel=9)


def package_target(
    target: str, version: str, target_dir: Path, out_dir: Path, epoch: int
) -> int:
    """Package both tools for one target and write their checksum sidecars.

    Parameters
    ----------
    target : str
        Target triple; a name containing `windows` selects `.exe` binaries and zip archives.
    version : str
        Release version embedded in the archive names.
    target_dir : Path
        Cargo target directory holding `<target>/release/<tool>`.
    out_dir : Path
        Directory to write archives and sidecars into; created if missing.
    epoch : int
        Modification time of every archive member, in seconds since the epoch.

    Returns
    -------
    int
        0 on success, 1 if a built binary is missing.
    """
    windows = "windows" in target
    out_dir.mkdir(parents=True, exist_ok=True)
    for tool in TOOLS:
        stem = f"{tool}-{target}-v{version}"
        binary = target_dir / target / "release" / (tool + (".exe" if windows else ""))
        if not binary.is_file():
            print(f"package.py: missing {binary}", file=sys.stderr)
            return 1
        archive = out_dir / f"{stem}.{'zip' if windows else 'tgz'}"
        (write_zip if windows else write_tgz)(archive, stem, binary, epoch)
        digest = sha256_file(archive)
        (out_dir / f"{archive.name}.sha256").write_text(
            f"{digest}  {archive.name}\n", encoding="utf-8"
        )
        print(f"{archive.name} {digest}")
    return 0


def main(argv: list[str], environ: Mapping[str, str] = os.environ) -> int:
    """Read the command line and the epoch, then package one target.

    Requires `SOURCE_DATE_EPOCH` in the environment, the commit time in seconds, so archives
    do not depend on when they were built.

    Parameters
    ----------
    argv : list[str]
        Command line: program name, target triple, version, target directory, output directory.
    environ : Mapping[str, str]
        The environment to read `SOURCE_DATE_EPOCH` from; replace it to test without setting
        process-wide variables.

    Returns
    -------
    int
        0 on success, 1 if a built binary is missing, 2 on a usage error.
    """
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    epoch = int(environ["SOURCE_DATE_EPOCH"])
    return package_target(argv[1], argv[2], Path(argv[3]), Path(argv[4]), epoch)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
