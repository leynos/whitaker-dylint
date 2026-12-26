# Agent instructions

This repository is a fork of `trailofbits/dylint`. Upstream's contributor
instructions are in `CONTRIBUTING.md`; `docs/developers-guide.md` covers what is
specific to the fork.

## Following upstream

The fork must keep merging cleanly from upstream. Prefer new files to edits of
upstream files, leave upstream's code style and lint settings as they are, and
send nothing upstream without the owner's instruction.

## Gates

Run these before committing, one at a time:

- `make check-fmt`
- `make lint`
- `make typecheck`
- `make test`
- `make markdownlint`
- `make nixie`, when a Mermaid diagram changes

Some of upstream's tests, unit tests included, install and update Rust
toolchains. Run `make test` with `RUSTUP_HOME` pointing at a disposable
directory, and leave the integration tests to CI.

## Documentation

Follow `docs/documentation-style-guide.md`. `docs/contents.md` lists the
documents the fork maintains. The checks under `make markdownlint` cover those
only. Add a new document of the fork's own to
`OWNED_MARKDOWN` in the `Makefile` and leave it out of the exclusions in
`typos.local.toml`. The gates fail if a listed file is missing.

<!-- typos-config-builder:agents-md:start -->

## Spelling

- `make spelling` runs the pinned `typos-config-builder gate`, which
  regenerates `typos.toml` from the shared en-GB-oxendict dictionary and
  `typos.local.toml`, then checks spelling and the shared phrase corrections.
- `typos.toml` is generated: never edit it by hand. Put narrow
  repository-specific exceptions in `typos.local.toml`, as exact or full-line
  patterns rather than bare accepted words.
- When `make spelling` changes `typos.toml`, commit the regenerated file. If
  the change is unrelated to your work, commit it in a separate base pull
  request and stack your branch on it, so each review diff stays focused.

<!-- typos-config-builder:agents-md:end -->
