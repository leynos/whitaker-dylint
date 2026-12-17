#!/usr/bin/env bash
# Build cargo-dylint and dylint-link reproducibly.
#
# Usage: .github/scripts/dylint_binaries/build.sh TARGET [TARGET_DIR]
#
# The host toolchain comes from .github/scripts/dylint_binaries/toolchain, never from a floating channel.
# `dylint/__driver_from_crates_io` keeps the build machine's `driver` path out of the binary, so
# the binaries run anywhere; without it `cargo dylint` would look for `../driver` on the machine
# that built it. Release binaries therefore fall back to building the driver from crates.io, and
# dylint-driver assets (see docs/dylint_binaries.md) exist so consumers need not.
set -euo pipefail

target=${1:?usage: build.sh TARGET [TARGET_DIR]}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd -P)
toolchain=$(tr -d '[:space:]' <"$root/.github/scripts/dylint_binaries/toolchain")
target_dir=${2:-$root/target}
cargo_home=${CARGO_HOME:-$HOME/.cargo}

# Seconds since the epoch of the commit being built, so that nothing depends on the build time.
SOURCE_DATE_EPOCH=$(git -C "$root" log -1 --format=%ct)
export SOURCE_DATE_EPOCH

# Git Bash on Windows reports MSYS paths (`/d/a/...`), but rustc emits native ones (`D:\a\...`),
# and a remap prefix only matches the form rustc uses.
native_path() {
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -w "$1"
    else
        printf '%s' "$1"
    fi
}

flags=("--remap-path-prefix=$(native_path "$root")=/build" "--remap-path-prefix=$(native_path "$cargo_home")=/cargo" "-Cstrip=symbols")
case "$target" in
    *-windows-msvc)
        flags+=("-Clink-arg=/Brepro")
        # C dependencies such as libgit2 embed `__FILE__`, which `--remap-path-prefix` does not
        # reach; `cl` trims a path prefix from it with /d1trimfile, which the `cc` crate passes on.
        export "CFLAGS_${target//-/_}=/d1trimfile:$(native_path "$cargo_home")\\ /d1trimfile:$(native_path "$root")\\"
        ;;
esac
export RUSTFLAGS="${flags[*]}"
export CARGO_INCREMENTAL=0

cd "$root"
rustup toolchain install "$toolchain" --profile minimal --target "$target" >/dev/null
cargo "+$toolchain" build --locked --release --target "$target" --target-dir "$target_dir" \
    -p cargo-dylint -p dylint-link --features=dylint/__driver_from_crates_io
