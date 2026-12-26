# Nightly compatibility of lint registration

`dylint_linting`'s `declare_*_lint!` and `impl_*_lint!` macros expand to rustc's
`declare_lint!`. rustc has changed that macro in ways that affect lint
libraries. The `Lint registration` workflow builds
`fixtures/declare_lint_registration` on both sides of each change.

- Nightly 2026-10-22 and later (rustc commit date 2026-10-21): `declare_lint!`
  builds `Lint` with `..` (default field values), which is feature-gated in the
  calling crate. Handled by each lint library enabling
  `#![feature(default_field_values)]`.
- Nightly 2026-11-24 and later (rustc commit date 2026-11-23):
  `ErrorOutputType` moved from `rustc_session::config` to
  `rustc_session::output`. Handled by `dylint_linting`; upstream v6.6.0 already
  avoids naming the type.
- Nightly 2026-12-10 and later (the change landed on or before rustc commit
  date 2026-12-09): `declare_lint!` requires a trailing comma after the
  description (rust-lang/rust#167285). Earlier definitions accept one, so
  `dylint_linting` always writes it.

A lint library built for nightly-2026-10-22 or later therefore needs, at the
top of its `lib.rs`:

```rust
#![feature(default_field_values)]
```

Older nightlies accept the attribute but warn that it is unused, so a library
that must build on both sides of the break can guard it with a `cfg` set from
`rustc -vV`'s `commit-date`; see `fixtures/declare_lint_registration/build.rs`.

`dylint_linting` cannot supply the feature on the library's behalf: the `..`
comes from rustc's own macro, so `allow_internal_unstable` on a wrapper macro
does not cover it before about nightly-2026-11-24, and a wrapper would have to
copy rustc's `Lint` field set.
