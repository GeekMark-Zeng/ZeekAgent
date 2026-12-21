#![cfg(windows)]
use std::fs;
use std::os::windows::process::CommandExt;
use std::path::Path;
use std::process::Command;
use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
use zeekagent_supervisor::owner::BrowserFiles;

fn request(profile: &Path) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_zeekagent-browser-worker"));
    command
        .args(["--owner", "1", "--profile"])
        .arg(profile)
        .creation_flags(CREATE_NO_WINDOW)
        .env("ZEEK_BROWSER_TICKET", "0a".repeat(32));
    command
}

#[test]
fn unowned_windows_are_rejected_before_launching_a_browser() {
    let temp = tempfile::tempdir().unwrap();
    let profile = temp.path().join("profile");
    fs::create_dir(&profile).unwrap();
    let result = request(&profile).output().unwrap();
    assert!(!result.status.success());
    assert!(result.stdout.is_empty());
    let error = String::from_utf8(result.stderr).unwrap();
    assert!(error.starts_with("BROWSER_FAILURE Worker "));
    assert!(!error.contains(&"0a".repeat(32)));
    assert!(!error.contains("BROWSER_STAGE"));
}

#[test]
fn a_worker_cannot_open_an_existing_chromium_profile() {
    let temp = tempfile::tempdir().unwrap();
    let profile = temp.path().join("profile");
    fs::create_dir(&profile).unwrap();
    fs::write(profile.join("preferences"), b"private").unwrap();
    let image = std::env::current_exe().unwrap();
    assert!(BrowserFiles::open(&image, &profile, None).is_err());
    assert_eq!(fs::read(profile.join("preferences")).unwrap(), b"private");
}

#[test]
fn the_pinned_worker_entry_cannot_change_between_verification_and_startup() {
    let temp = tempfile::tempdir().unwrap();
    let profile = temp.path().join("profile");
    fs::create_dir(&profile).unwrap();
    let entry = temp.path().join("trusted.cjs");
    fs::write(&entry, b"trusted").unwrap();
    let image = std::env::current_exe().unwrap();
    let pinned = BrowserFiles::open(&image, &profile, Some(&entry)).unwrap();
    assert!(fs::write(&entry, b"changed").is_err());
    assert!(fs::rename(&profile, temp.path().join("new")).is_err());
    drop(pinned);
    assert_eq!(fs::read(&entry).unwrap(), b"trusted");
    fs::write(entry, b"changed").unwrap();
}
