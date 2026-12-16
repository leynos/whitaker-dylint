//! Sets `cfg(default_field_values)` on nightlies whose `declare_lint!` builds the `Lint` with `..`
//! (rustc commit date 2026-10-21 onwards, that is, nightly-2026-10-22 and later). A lint library
//! must then enable `#![feature(default_field_values)]` itself.
use std::{env, process::Command};

fn main() {
    println!("cargo::rustc-check-cfg=cfg(default_field_values)");
    println!("cargo::rerun-if-changed=build.rs");
    let rustc = env::var_os("RUSTC").expect("`RUSTC` is set by Cargo");
    let output = Command::new(rustc)
        .arg("-vV")
        .output()
        .expect("`rustc -vV` runs");
    let stdout = String::from_utf8(output.stdout).expect("`rustc -vV` prints UTF-8");
    let date = stdout
        .lines()
        .find_map(|line| line.strip_prefix("commit-date: "))
        .expect("`rustc -vV` reports a commit date");
    // ISO dates compare correctly as strings.
    if date >= "2026-10-21" {
        println!("cargo::rustc-cfg=default_field_values");
    }
}
