# Developer's guide

This guide covers repository tooling that is specific to this fork. Upstream's
own contributor instructions are in `CONTRIBUTING.md`.

## Dylint binaries release machinery

The `Dylint binaries` workflow and the scripts under
`.github/scripts/dylint_binaries/` build and publish `cargo-dylint` and
`dylint-link`. What a release contains and how a consumer verifies it are in
[Prebuilt Dylint binaries]. This section is for people changing the machinery.

Requirements:

- Python 3.12 or later for every script in the directory. The scripts use only
  the standard library, and the workflow runs them with `python3 -I`.
- The GitHub CLI, `gh`, for `release.py publish`. The tests replace it with a
  fake.
- Docker, for `container-build.sh`, which runs `build.sh` for the Linux x86_64
  target inside the image in `build-image/Dockerfile`. The other targets build
  on the runner directly.
- The host toolchain pinned in `.github/scripts/dylint_binaries/toolchain`.
  `build.sh` reads that file, and builds with `--locked` and the
  reproducibility settings described in `dylint_binaries.md`. Change the pin in
  that file only; do not name a toolchain in the workflow.

Running the tests:

```sh
python3 -I .github/scripts/dylint_binaries/test_release.py
python3 -I .github/scripts/dylint_binaries/test_package.py
python3 -I .github/scripts/dylint_binaries/test_smoke.py
python3 -I .github/scripts/dylint_binaries/test_workflow.py
```

`test_release.py` runs `release.py` against a fake `gh` that records its calls.
One test walks every combination of a three-asset release (each asset absent,
identical or different; draft or published; with or without an unexpected
asset) and checks that a published release is never modified, that a draft is
completed only when every asset it already holds is identical, and that nothing
is ever deleted. `release.py` keeps deciding (`plan`, a pure function) apart
from reading GitHub (`release_assets`) and acting on it (`publish`), and takes
`gh` as a parameter. The workflow runs all four test files, and the builds wait
for them.

`test_workflow.py` tests the two steps the workflow's `plan` job runs, which
live in `plan.sh` and `versions.sh` so that they can be tested: the four event
routes (pushed tag, pull request, dry-run dispatch, publishing dispatch), the
refusal of a publishing dispatch whose tag is not `binaries-v*`, and the
requirement that `cargo-dylint` and `dylint-link` declare one version.

Triggers: a pull request that touches the build runs the whole workflow as a
dry run, and so does a manual dispatch with `dry_run` left on. Only a
`binaries-v*` tag, or a dispatch with `dry_run` off and an existing tag,
publishes. A dry run keeps its assets as the `release-dry-run` workflow
artefact.

`release.yml` is upstream's crates.io release workflow. Every job in it is
guarded with `if: github.repository == 'trailofbits/dylint'`, so it does
nothing in this fork.

## Local gates

The `Makefile` holds the fork's gates, which `AGENTS.md` lists in the order to
run them. `make lint`, `make typecheck` and `make test` cover `cargo-dylint`,
`dylint` and `dylint_testing`. `make test` runs library and binary unit tests,
one at a time because parallel toolchain installs into one `RUSTUP_HOME`
collide, and leaves integration tests to CI. `make markdownlint` also runs
`make spelling`. Both `make markdownlint` and `make nixie` run
`make owned-markdown` first, which fails when a document listed in
`OWNED_MARKDOWN` is missing.

Tool requirements:

- `rustup`, with a stable toolchain for the gates and a nightly with `rustfmt`
  for `make check-fmt`. The unit tests install further toolchains, so point
  `RUSTUP_HOME` at a disposable directory.
- `uv`, which runs `typos-config-builder` for `make spelling` under Python 3.14.
  `TYPOS_CONFIG_BUILDER_VERSION` in the `Makefile` pins the builder's release.
- `markdownlint-cli2`, for `make markdownlint`.
- `nixie`, for `make nixie`.

[Prebuilt Dylint binaries]: dylint_binaries.md
