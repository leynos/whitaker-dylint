//! Smallest possible lint library: it exercises `declare_late_lint!`, whose
//! expansion forwards the description to rustc's `declare_lint!`. It has no
//! `clippy_utils` dependency, so it builds on any nightly with `rustc-dev`
//! regardless of which Clippy revision the example lints pin.
#![feature(rustc_private)]
// Since nightly-2026-10-22, rustc's `declare_lint!` needs this in the calling crate.
#![cfg_attr(default_field_values, feature(default_field_values))]

use rustc_lint::LateLintPass;

dylint_linting::declare_late_lint! {
    /// ### What it does
    ///
    /// Nothing. It exists only to prove that lint registration compiles.
    pub DECLARE_LINT_REGISTRATION,
    Allow,
    "registration smoke test"
}

impl<'tcx> LateLintPass<'tcx> for DeclareLintRegistration {}
