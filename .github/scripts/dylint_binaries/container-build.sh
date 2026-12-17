#!/usr/bin/env bash
# Run build.sh for one target inside the pinned build image.
#
# Usage: .github/scripts/dylint_binaries/container-build.sh TARGET
#
# The output goes to `target/` in the checkout, as with build.sh.
#
# Both the build job and the rebuild job call this script, so the image and the way it is run have
# one definition. The container runs as the calling user, with the checkout and the Rust directories
# mounted at their host paths, so `--remap-path-prefix` and file ownership behave as on the host.
# Rust itself is the toolchain named in `toolchain`, which build.sh installs with the host's rustup
# into RUSTUP_HOME. Only the variables named below enter the container; no credentials do.
set -euo pipefail

target=${1:?usage: container-build.sh TARGET}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
root=$(cd "$here/../../.." && pwd -P)
engine=${CONTAINER_ENGINE:-docker}
cargo_home=${CARGO_HOME:-$HOME/.cargo}
rustup_home=${RUSTUP_HOME:-$HOME/.rustup}
mkdir -p "$cargo_home" "$rustup_home"

image=dylint-build:local
"$engine" build --quiet --tag "$image" "$here/build-image" >/dev/null

# Rootless Podman maps the calling user to a different one unless told to keep the id.
user=(--user "$(id -u):$(id -g)")
engine_version=$("$engine" --version 2>&1 || true)
if [[ "${engine_version,,}" == *podman* ]]; then
    user+=(--userns=keep-id)
fi

"$engine" run --rm "${user[@]}" \
    --volume "$root:$root" \
    --volume "$cargo_home:$cargo_home" \
    --volume "$rustup_home:$rustup_home" \
    --workdir "$root" \
    --env HOME=/tmp \
    --env "CARGO_HOME=$cargo_home" \
    --env "RUSTUP_HOME=$rustup_home" \
    --env "PATH=$cargo_home/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    "$image" \
    .github/scripts/dylint_binaries/build.sh "$target"
