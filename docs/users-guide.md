# Users' guide

Dylint runs Rust lints loaded from dynamic libraries. Upstream maintains the
user documentation: start with the [repository README], then
[how Dylint works].

## First run

Install `cargo-dylint` and `dylint-link`, then run upstream's general-purpose
example lints on the workspace in the current directory:

```sh
cargo install cargo-dylint dylint-link
cargo dylint --git https://github.com/trailofbits/dylint --pattern examples/general
```

## What this fork adds

- Prebuilt `cargo-dylint` and `dylint-link` binaries. See
  [Prebuilt Dylint binaries].
- The supported nightly toolchains are recorded in [Nightly compatibility].

[Nightly compatibility]: nightly_compatibility.md
[Prebuilt Dylint binaries]: dylint_binaries.md
[how Dylint works]: how_dylint_works.md
[repository README]: ../README.md
