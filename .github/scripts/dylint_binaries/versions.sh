#!/usr/bin/env bash
# Read the release version and the host toolchain, and check that the two tools agree.
#
# Run from the repository root. Appends `version` and `toolchain` to the file named by
# GITHUB_OUTPUT. Exits 1 if `cargo-dylint` and `dylint-link` declare different versions, or if
# either declares none.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' cargo-dylint/Cargo.toml | head -n 1)
link_version=$(sed -n 's/^version = "\(.*\)"$/\1/p' dylint-link/Cargo.toml | head -n 1)
[[ -n "$version" && "$version" = "$link_version" ]] || {
  echo "::error::cargo-dylint ($version) and dylint-link ($link_version) versions differ"
  exit 1
}
{
  echo "version=$version"
  echo "toolchain=$(tr -d '[:space:]' <"$here/toolchain")"
} >>"${GITHUB_OUTPUT:?}"
