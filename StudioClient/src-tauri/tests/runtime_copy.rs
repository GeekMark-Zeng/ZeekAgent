#[path = "../build-support/runtime_resources.rs"]
mod runtime_resources;

use runtime_resources::clear_runtime_copy;
use std::{fs, path::PathBuf};

fn output(root: &std::path::Path) -> PathBuf {
    let out = root.join("target/release/build/zeekagent-studio-test/out");
    fs::create_dir_all(&out).unwrap();
    out
}

#[test]
fn removes_old_runtime_metadata_and_modules_without_changing_other_files() {
    let root = tempfile::tempdir().unwrap();
    let out = output(root.path());
    let runtime = root.path().join("target/release/core-runtime");
    fs::create_dir_all(runtime.join("Lib/site-packages/old.dist-info")).unwrap();
    fs::write(
        runtime.join("Lib/site-packages/old.dist-info/METADATA"),
        "old",
    )
    .unwrap();
    fs::write(runtime.join("old_module.py"), "old").unwrap();
    for file in [
        "resources/core-runtime/new.py",
        "data/zeek.db",
        "target/release/zeekagent-studio.exe",
    ] {
        let path = root.path().join(file);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, "preserved").unwrap();
    }
    assert!(clear_runtime_copy(&out).unwrap());
    assert!(!runtime.exists());
    for file in [
        "resources/core-runtime/new.py",
        "data/zeek.db",
        "target/release/zeekagent-studio.exe",
    ] {
        assert_eq!(
            fs::read_to_string(root.path().join(file)).unwrap(),
            "preserved"
        );
    }
}

#[test]
fn a_fresh_output_directory_needs_no_cleanup() {
    let root = tempfile::tempdir().unwrap();
    assert!(!clear_runtime_copy(&output(root.path())).unwrap());
}

#[test]
fn rejects_non_cargo_paths_without_removing_neighboring_data() {
    let root = tempfile::tempdir().unwrap();
    fs::create_dir_all(root.path().join("core-runtime")).unwrap();
    fs::write(root.path().join("core-runtime/user.txt"), "preserved").unwrap();
    assert!(clear_runtime_copy(root.path()).is_err());
    assert_eq!(
        fs::read_to_string(root.path().join("core-runtime/user.txt")).unwrap(),
        "preserved"
    );
}

#[test]
fn rejects_an_unexpected_runtime_file_without_deleting_it() {
    let root = tempfile::tempdir().unwrap();
    let out = output(root.path());
    let runtime = root.path().join("target/release/core-runtime");
    fs::write(&runtime, "preserved").unwrap();
    assert!(clear_runtime_copy(&out).is_err());
    assert_eq!(fs::read_to_string(runtime).unwrap(), "preserved");
}
