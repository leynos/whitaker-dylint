//! Driver-build refusal tests that never run a compiler or cached driver.

use super::*;
use anyhow::Error;
use std::cell::Cell;

/// Check that refusing absent, outdated, or unverifiable drivers skips the build closure.
#[test]
fn refuses_missing_outdated_and_unverifiable_drivers_without_building() {
    for (status, reason) in [
        (Ok(DriverStatus::Missing), "missing"),
        (Ok(DriverStatus::Outdated), "outdated"),
        (Err(anyhow!("version query failed")), "unverifiable"),
    ] {
        let built = Cell::new(false);
        let opts = opts::Dylint {
            no_driver_build: true,
            ..Default::default()
        };
        let result = ensure_driver(&opts, Path::new("cached-driver"), status, || {
            built.set(true);
            Ok(())
        });
        assert!(!built.get(), "the {reason} driver must not be built");
        let message = result.err().as_ref().map_or_default(ToString::to_string);
        assert!(message.contains(reason), "{message}");
        assert!(message.contains("cached-driver"), "{message}");
        assert!(message.contains("--no-driver-build"), "{message}");
    }
}

/// Check that the default policy builds when the cached driver cannot be used.
#[test]
fn defaults_still_build_missing_outdated_and_unverifiable_drivers() {
    for status in [
        Ok(DriverStatus::Missing),
        Ok(DriverStatus::Outdated),
        Err(anyhow!("version query failed")),
    ] {
        let built = Cell::new(false);
        let result = ensure_driver(
            &opts::Dylint::default(),
            Path::new("cached-driver"),
            status,
            || {
                built.set(true);
                Ok(())
            },
        );
        assert!(
            result.is_ok(),
            "default behavior should rebuild the driver: {result:?}"
        );
        assert!(
            built.get(),
            "default behavior must invoke the build operation"
        );
    }
}

/// Check that a current cached driver is reused under either build policy.
#[test]
fn current_driver_is_reused_with_or_without_refusal() {
    for no_driver_build in [false, true] {
        let opts = opts::Dylint {
            no_driver_build,
            ..Default::default()
        };
        let built = Cell::new(false);
        let result = ensure_driver(
            &opts,
            Path::new("cached-driver"),
            Ok(DriverStatus::Current),
            || {
                built.set(true);
                Ok(())
            },
        );
        assert!(
            result.is_ok(),
            "a current driver must remain usable: {result:?}"
        );
        assert!(!built.get(), "a current driver must not be rebuilt");
    }
}

#[test]
fn default_mode_propagates_build_failures() {
    let result = ensure_driver(
        &opts::Dylint::default(),
        Path::new("cached-driver"),
        Ok(DriverStatus::Missing),
        || Err(anyhow!("build failed")),
    );
    assert_eq!(
        Some("build failed"),
        result.err().as_ref().map(ToString::to_string).as_deref()
    );
}

/// Check that a quiet refusal retains the probe error and never starts a build.
#[test]
fn quiet_unverifiable_refusal_preserves_the_probe_error_and_skips_build() -> Result<()> {
    let opts = opts::Dylint {
        no_driver_build: true,
        quiet: true,
        ..Default::default()
    };
    let original_error = transient_io_error(
        std::io::ErrorKind::PermissionDenied,
        "cache replacement in progress",
    );
    let built = Cell::new(false);
    let error = ensure_driver(
        &opts,
        Path::new("cached-driver"),
        Err(original_error),
        || {
            built.set(true);
            Ok(())
        },
    )
    .err()
    .ok_or_else(|| anyhow!("quiet refusal must still return its probe error"))?;

    assert!(error.to_string().contains("cached-driver"));
    assert!(error.to_string().contains("unverifiable"));
    assert!(error.to_string().contains("--no-driver-build"));
    assert_eq!(
        "cache replacement in progress",
        error.root_cause().to_string()
    );
    assert!(!built.get(), "refusal must not invoke the build operation");
    Ok(())
}

/// Check that transient missing and I/O probe results retry before reusing a current driver.
#[test]
fn transient_missing_and_io_probe_errors_retry_then_reuse_current_driver() -> Result<()> {
    for first_probe in [
        Ok(DriverStatus::Missing),
        Err(transient_io_error(
            std::io::ErrorKind::NotFound,
            "driver cache entry not present during replacement",
        )),
        Err(transient_io_error(
            std::io::ErrorKind::PermissionDenied,
            "driver cache entry locked during replacement",
        )),
    ] {
        assert_transient_probe_retries_and_reuses_current(first_probe)?;
    }
    Ok(())
}

/// Check that current, outdated, and non-I/O probe results are returned without retrying.
#[test]
fn current_outdated_and_non_io_probe_errors_are_not_retried() -> Result<()> {
    for (response, expected) in [
        (Ok(DriverStatus::Current), "current"),
        (Ok(DriverStatus::Outdated), "outdated"),
    ] {
        let calls = Cell::new(0);
        let mut response = Some(response);
        let result = retry_transient_driver_probe(|| -> Result<DriverStatus> {
            calls.set(calls.get() + 1);
            response
                .take()
                .ok_or_else(|| anyhow!("non-retryable results must probe only once"))?
        });

        assert_eq!(1, calls.get());
        assert!(
            matches!(
                (expected, &result),
                ("current", Ok(DriverStatus::Current)) | ("outdated", Ok(DriverStatus::Outdated))
            ),
            "unexpected probe result: {result:?}"
        );
    }

    let calls = Cell::new(0);
    let mut response = Some(Err(anyhow!("Could not parse driver version `invalid`")));
    let result = retry_transient_driver_probe(|| -> Result<DriverStatus> {
        calls.set(calls.get() + 1);
        response
            .take()
            .ok_or_else(|| anyhow!("non-retryable errors must probe only once"))?
    });
    let error = result
        .err()
        .ok_or_else(|| anyhow!("parse errors must propagate"))?;
    assert_eq!(1, calls.get());
    assert!(error.to_string().contains("Could not parse driver version"));
    Ok(())
}

/// Check that persistent absence stops after three probes and still refuses to build.
#[test]
fn persistent_missing_probe_stops_after_three_attempts_and_refuses_build() -> Result<()> {
    let calls = Cell::new(0);
    let status = retry_transient_driver_probe(|| {
        calls.set(calls.get() + 1);
        Ok(DriverStatus::Missing)
    });
    let built = Cell::new(false);
    let opts = opts::Dylint {
        no_driver_build: true,
        ..Default::default()
    };
    let error = ensure_driver(&opts, Path::new("cached-driver"), status, || {
        built.set(true);
        Ok(())
    })
    .err()
    .ok_or_else(|| anyhow!("persistent missing driver must be refused"))?;

    assert_eq!(3, calls.get());
    assert!(error.to_string().contains("is missing"));
    assert!(error.to_string().contains("--no-driver-build"));
    assert!(!built.get(), "refusal must not invoke the build operation");
    Ok(())
}

fn transient_io_error(kind: std::io::ErrorKind, message: &str) -> Error {
    Error::new(std::io::Error::new(kind, message)).context("driver status probe failed")
}

/// Retry a transient probe result and verify that the current driver is reused.
fn assert_transient_probe_retries_and_reuses_current(
    first_probe: Result<DriverStatus>,
) -> Result<()> {
    let calls = Cell::new(0);
    let mut responses = [first_probe, Ok(DriverStatus::Current)].into_iter();
    let status = retry_transient_driver_probe(|| -> Result<DriverStatus> {
        calls.set(calls.get() + 1);
        responses
            .next()
            .ok_or_else(|| anyhow!("the transient result must be followed by a current driver"))?
    });
    let built = Cell::new(false);
    let opts = opts::Dylint {
        no_driver_build: true,
        ..Default::default()
    };
    let result = ensure_driver(&opts, Path::new("cached-driver"), status, || {
        built.set(true);
        Ok(())
    });

    assert_eq!(2, calls.get());
    result.context("a current retry result must be reused")?;
    assert!(!built.get(), "reusing a current driver must not build");
    Ok(())
}

/// Check that the version probe finds the toolchain's libraries through the rustup home, and
/// compares the version it then reads.
#[cfg(unix)]
#[cfg_attr(dylint_lib = "general", allow(non_thread_safe_call_in_test))]
#[test]
fn the_version_probe_searches_the_toolchain_library_directory() -> Result<()> {
    let tempdir = tempdir().with_context(|| "`tempdir` failed")?;
    let rustup_home = tempdir.path().join("rustup");
    let lib = rustup_home.join("toolchains/nightly-test/lib");
    for (version, outdated) in [("0.0.1", true), (env!("CARGO_PKG_VERSION"), false)] {
        let driver = stub_driver(tempdir.path(), &lib, version)?;
        let command = driver_command_with("nightly-test", &driver, Some(&rustup_home), None)?;
        let reported = is_older(command)?;
        assert_eq!(outdated, reported, "driver reporting {version}");
    }
    Ok(())
}

/// Check that a driver that cannot load its libraries is unverifiable, so that refusal rejects it
/// rather than treating it as current.
#[cfg(unix)]
#[cfg_attr(dylint_lib = "general", allow(non_thread_safe_call_in_test))]
#[test]
fn a_driver_that_cannot_load_is_refused_not_trusted() -> Result<()> {
    let tempdir = tempdir().with_context(|| "`tempdir` failed")?;
    let lib = tempdir.path().join("rustup/toolchains/nightly-test/lib");
    let driver = stub_driver(tempdir.path(), &lib, env!("CARGO_PKG_VERSION"))?;

    // Without a rustup home the stub cannot find its library, as in the failure being fixed.
    let command = driver_command_with("nightly-test", &driver, None, None)?;
    let status = is_older(command).map(|outdated| {
        if outdated {
            DriverStatus::Outdated
        } else {
            DriverStatus::Current
        }
    });
    assert!(status.is_err(), "the probe must fail: {status:?}");

    let opts = opts::Dylint {
        no_driver_build: true,
        quiet: true,
        ..Default::default()
    };
    let built = Cell::new(false);
    let message = ensure_driver(&opts, &driver, status, || {
        built.set(true);
        Ok(())
    })
    .err()
    .as_ref()
    .map_or_default(ToString::to_string);
    assert!(message.contains("unverifiable"), "{message}");
    assert!(message.contains("--no-driver-build"), "{message}");
    assert!(!built.get(), "refusal must not build");
    Ok(())
}

/// Write an executable stub driver that reports `version` only if the loader's search path starts
/// with `lib`, as a real driver needs to find the toolchain's `rustc_driver` library.
#[cfg(unix)]
fn stub_driver(dir: &Path, lib: &Path, version: &str) -> Result<PathBuf> {
    use std::{
        fs::{Permissions, set_permissions},
        os::unix::fs::PermissionsExt,
    };

    let var = dylib_path_var().ok_or_else(|| anyhow!("no loader variable on this platform"))?;
    let driver = dir.join("dylint-driver");
    write(
        &driver,
        format!(
            "#!/bin/sh\ncase \"${var}\" in\n  \"{lib}\"|\"{lib}\":*) echo \"nightly-test {version}\" ;;\n  *) echo \"error while loading shared libraries\" >&2; exit 127 ;;\nesac\n",
            lib = lib.display(),
        ),
    )
    .with_context(|| format!("`write` failed for `{}`", driver.display()))?;
    set_permissions(&driver, Permissions::from_mode(0o755))
        .with_context(|| format!("`set_permissions` failed for `{}`", driver.display()))?;
    Ok(driver)
}

/// Check that the command that `cargo dylint list` and the version probe both run puts the
/// toolchain's library directory first on the loader's search path, ahead of what was inherited.
#[cfg(unix)]
#[test]
fn the_shared_driver_command_gets_the_toolchain_library_directory() -> Result<()> {
    let rustup_home = Path::new("/rustup");
    let command = driver_command_with(
        "nightly-test",
        Path::new("cached-driver"),
        Some(rustup_home),
        Some(OsStr::new("/inherited")),
    )?;
    let var = dylib_path_var().ok_or_else(|| anyhow!("no loader variable on this platform"))?;
    let value = command
        .get_envs()
        .find_map(|(name, value)| (name == var).then_some(value))
        .flatten()
        .ok_or_else(|| anyhow!("the command does not set {var}"))?;
    let entries = split_paths(value).collect::<Vec<_>>();
    assert_eq!(
        vec![
            PathBuf::from("/rustup/toolchains/nightly-test/lib"),
            PathBuf::from("/inherited")
        ],
        entries
    );
    Ok(())
}

/// Check that the loader search path never gains an empty entry, which would mean the current
/// directory, whether the inherited value is unset, empty or holds an empty entry.
#[cfg(unix)]
#[test]
fn the_probe_search_path_has_no_empty_entries() -> Result<()> {
    let lib = PathBuf::from("/tc/lib");
    for (inherited, expected) in [
        (None, vec!["/tc/lib"]),
        (Some(""), vec!["/tc/lib"]),
        (Some("a::b"), vec!["/tc/lib", "a", "b"]),
        (Some(":a:"), vec!["/tc/lib", "a"]),
    ] {
        let path = prepend_library_dir(lib.clone(), inherited.map(OsStr::new))?;
        let entries = split_paths(&path)
            .map(|entry| entry.display().to_string())
            .collect::<Vec<_>>();
        assert_eq!(expected, entries, "inherited {inherited:?}");
    }
    Ok(())
}

/// Check that only refusal mode on Windows reprobes a transient result, and that every other
/// combination probes exactly once.
#[test]
fn only_refusal_on_windows_retries_the_probe() {
    for (no_driver_build, windows, expected_probes) in [
        (true, true, 2),
        (false, true, 1),
        (true, false, 1),
        (false, false, 1),
    ] {
        let opts = opts::Dylint {
            no_driver_build,
            ..Default::default()
        };
        let calls = Cell::new(0);
        let mut responses = [Ok(DriverStatus::Missing), Ok(DriverStatus::Current)].into_iter();
        let status = probe_driver_status(&opts, windows, || {
            calls.set(calls.get() + 1);
            responses.next().unwrap_or(Ok(DriverStatus::Current))
        });
        assert_eq!(
            expected_probes,
            calls.get(),
            "refusing builds: {no_driver_build}, Windows: {windows}"
        );
        let expected_status = if expected_probes == 2 {
            "Current"
        } else {
            "Missing"
        };
        assert_eq!(
            expected_status,
            format!("{:?}", status.unwrap_or(DriverStatus::Outdated)),
            "refusing builds: {no_driver_build}, Windows: {windows}"
        );
    }
}
