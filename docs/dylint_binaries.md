# Prebuilt Dylint binaries

The `Dylint binaries` workflow (`.github/workflows/dylint-binaries.yml`) builds `cargo-dylint` and
`dylint-link` from this repository's source and publishes them as a GitHub release, so a consumer
such as Whitaker can download a verified binary instead of compiling one.

This is separate from upstream's `release.yml`, which publishes to crates.io and only runs in
`trailofbits/dylint`. Every job in `release.yml` is guarded so that it skips in this fork.

## What a release contains

For each of five targets (`x86_64-unknown-linux-gnu`, `aarch64-unknown-linux-gnu`,
`x86_64-apple-darwin`, `aarch64-apple-darwin` and `x86_64-pc-windows-msvc`) and each tool:

- `<tool>-<target>-v<crate version>.tgz` (`.zip` for Windows), holding
  `<tool>-<target>-v<crate version>/<binary>`. These are the names and layout of Whitaker's own
  dependency archives.
- `<archive>.sha256`, in `sha256sum` format (`<hex>  <archive>`).

Each release also carries `SHA256SUMS`, covering every other asset, and `manifest.json`, recording
the source commit, the host toolchain and each asset's digest, size, tool and target.

The Linux x86_64 binaries are built on Ubuntu 22.04, so they need no glibc newer than 2.35.

Maintaining the machinery needs Python 3.12 or later and the GitHub CLI (`gh`); see
[the developer's guide](developers-guide.md).

## Triggers

Nothing in the workflow creates a tag or chooses a version. The maintainer does that:

- Push a tag named `binaries-v<anything>`, for example `binaries-v6.6.0-1`. The tag name is the
  maintainer's to choose; `binaries-v*` is only the pattern the workflow listens for, and it is
  deliberately not `v*`, which is upstream's crates.io release pattern. The workflow builds that
  tag and publishes a release of the same name.
- Or run the workflow by hand. With `dry_run` on (the default) it builds the selected branch and
  keeps the result as a workflow artifact, publishing nothing. With it off, `tag` names an existing
  tag to publish.

## Why releases, and why not a rolling release

Whitaker's rolling release suits lint libraries, which change with every commit. `cargo-dylint` and
`dylint-link` are pinned by version, and what a consumer wants is a name that never changes
meaning. A rolling tag moves by design.

A release is created as a draft, filled, checked against the digests GitHub records for each upload
and only then published. A published release is never modified: the script that publishes it has
no overwrite, replace or delete path. Re-running for a tag that is already published succeeds only
when every asset is byte-identical to the new build, and otherwise fails without touching it.

For GitHub to enforce the same rule, enable immutable releases in the repository settings. That is
the maintainer's choice and is not set by the workflow.

## Reproducibility

The host toolchain is pinned in `.github/scripts/dylint_binaries/toolchain` and the build uses `--locked`.
`SOURCE_DATE_EPOCH` is the commit's timestamp, build paths are remapped, symbols are stripped, and
archives are written with sorted members, zeroed owners and no gzip timestamp. The same commit
built at two different paths gives byte-identical binaries and archives. The `Rebuild and compare`
job checks this for Linux x86_64 on every run and fails the workflow if the two builds differ. The
other targets use the same settings, but only Linux x86_64 is checked, so this document does not
promise byte-identical binaries for them. Their archives are built deterministically from whatever
binary the build produced, and every archive is checked against its checksum before it is
published.

Binaries are built with `dylint/__driver_from_crates_io`, which keeps the build machine's `driver`
directory out of the binary. Without it `cargo dylint` would look for `../driver` on the machine
that built it. So when no prebuilt driver is present, a release binary builds the compiler driver
at run time from the crates.io `dylint_driver` crate of the same version.

## Verifying a download

```sh
tag=binaries-v6.6.0-1
base=https://github.com/leynos/whitaker-dylint/releases/download/$tag
name=cargo-dylint-x86_64-unknown-linux-gnu-v6.6.0.tgz
curl -fsSLO "$base/$name" -O "$base/$name.sha256"
sha256sum --check "$name.sha256"
```

For a pin, record the digest from `SHA256SUMS` or `manifest.json` of a published release.

## Consuming from Whitaker

Not done yet; adoption follows once a release has been cut here. It needs three changes in
Whitaker:

- `scripts/install-dylint-tools.sh`: point `release_base_url` at
  `https://github.com/leynos/whitaker-dylint/releases/download/<tag>`, change the archive
  extension from `.tar.gz` to `.tgz`, and replace the pinned digests with those from the release's
  `SHA256SUMS`. Replace the "use the system `dylint-link`" branch with an unconditional install of
  the pinned copy, which closes leynos/whitaker#730.
- The installer's `HttpDownloader`: use the same base URL for the two dependency archives.
- `installer/dependency-binaries.toml`: no change to the archive naming is needed.
