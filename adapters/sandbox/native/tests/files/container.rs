//! The output stream is data only. All writes still need native grants.
use super::*;
use zeekagent_sandbox::{ContainerOutput, ContainerSeal, StopToken};

fn seal(root: &Path) -> ContainerSeal {
    let source = files(root);
    let input = snapshot(&source, Default::default()).unwrap();
    ContainerSeal::bind(
        source,
        input,
        live().unwrap().binding,
        256 * 1024 * 1024,
        live,
    )
    .unwrap()
}

fn check(
    seal: ContainerSeal,
    entries: Vec<(&str, &[u8])>,
    folders: &[&str],
) -> zeekagent_sandbox::Result<ContainerOutput> {
    let data = entries
        .into_iter()
        .map(|(name, bytes)| (name.to_owned(), bytes.to_vec()))
        .collect::<Vec<_>>();
    let dirs = folders.iter().map(|s| s.to_string()).collect::<Vec<_>>();
    let digest = ContainerSeal::digest(&data, &dirs)?;
    seal.reconcile(data, dirs, &digest, &StopToken::default(), live)
}

#[test]
fn a_complete_output_applies_only_the_measured_difference() {
    let base = tempfile::tempdir().unwrap();
    let root = base.path();
    fs::write(root.join("delete.txt"), b"remove").unwrap();
    fs::write(root.join("retain.txt"), b"same").unwrap();
    fs::write(root.join("update.txt"), b"before").unwrap();
    let data = check(
        seal(root),
        vec![
            ("retain.txt", b"same"),
            ("new/out.bin", b"\0\xff"),
            ("update.txt", b"after"),
        ],
        &["new"],
    )
    .unwrap();
    let mut seen = Vec::new();
    data.visit(|name, _| {
        seen.push(name.to_owned());
        Ok(())
    })
    .unwrap();
    assert_eq!(seen, ["new/out.bin", "retain.txt", "update.txt"]);
    let (source, changes) = data.into_files();
    assert_eq!(
        changes.iter().map(|c| c.path()).collect::<Vec<_>>(),
        ["delete.txt", "new/out.bin", "update.txt"]
    );
    assert_eq!(fs::read(root.join("update.txt")).unwrap(), b"before");
    for item in changes {
        let change = item.prepare(&source).unwrap();
        let grant = allow(change.action());
        change.apply(grant, live, |_, _, _| Ok(())).unwrap();
    }
    assert!(!root.join("delete.txt").exists());
    assert_eq!(fs::read(root.join("update.txt")).unwrap(), b"after");
    assert_eq!(fs::read(root.join("new/out.bin")).unwrap(), b"\0\xff");
}

#[test]
fn aliases_and_noncanonical_relative_names_have_no_output_digest() {
    for path in [
        "",
        ".",
        "..",
        "../file",
        "a\\b",
        "folder/../file",
        "C:/file",
        "/absolute",
        "note:stream",
        ".git/config",
        ".ZEEK/settings",
        ".codex/session",
        "AUX.txt",
        "com1",
        "trailing. ",
        "SHORT~1.TXT",
        "a\0b",
        "a//b",
        "a/",
        "a/./b",
    ] {
        assert!(
            ContainerSeal::digest(&[(path.to_owned(), vec![])], &[]).is_err(),
            "{path}"
        );
    }
    assert!(ContainerSeal::digest(&[("A".into(), vec![]), ("a".into(), vec![])], &[]).is_err());
    assert!(ContainerSeal::digest(&[("dir".into(), vec![])], &["DIR".into()]).is_err());
    assert!(ContainerSeal::digest(&[("dir/leaf".into(), vec![])], &["Dir".into()]).is_err());
    assert!(ContainerSeal::digest(&[], &["one".into(), "one".into()]).is_err());
}

#[test]
fn the_original_file_cannot_be_reintroduced_with_an_alias() {
    let base = tempfile::tempdir().unwrap();
    fs::write(base.path().join("first.txt"), b"before").unwrap();
    assert!(check(seal(base.path()), vec![("FIRST.TXT", b"after")], &[]).is_err());
}

#[test]
fn a_missing_input_does_not_grant_overwrite_of_an_ignored_file() {
    let base = tempfile::tempdir().unwrap();
    let path = base.path().join(".env");
    fs::write(&path, b"synthetic").unwrap();
    assert!(check(seal(base.path()), vec![(".env", b"replace")], &[]).is_err());
    assert_eq!(fs::read(path).unwrap(), b"synthetic");
}

#[test]
fn an_unseen_live_directory_cannot_be_adopted_as_a_new_output_folder() {
    let base = tempfile::tempdir().unwrap();
    fs::create_dir(base.path().join(".cache")).unwrap();
    assert!(check(seal(base.path()), vec![(".cache/new", b"new")], &[".cache"]).is_err());
}

#[test]
fn an_unchanged_large_input_does_not_obstruct_a_small_change() {
    let base = tempfile::tempdir().unwrap();
    let large = vec![12u8; zeekagent_sandbox::MAX_FILE_BYTES + 1];
    fs::write(base.path().join("large.bin"), &large).unwrap();
    let output = check(
        seal(base.path()),
        vec![("large.bin", &large), ("small", b"edit")],
        &[],
    )
    .unwrap();
    let (_, files) = output.into_files();
    assert_eq!(files.len(), 1);
    assert_eq!(files[0].path(), "small");
}

#[test]
fn changed_bytes_obey_the_smaller_atomic_write_limit() {
    let base = tempfile::tempdir().unwrap();
    let large = vec![0; zeekagent_sandbox::MAX_FILE_BYTES + 1];
    assert!(matches!(
        check(seal(base.path()), vec![("large", &large)], &[]),
        Err(Error::FileLimit)
    ));
}

#[test]
fn a_smaller_frozen_container_budget_fences_the_complete_output() {
    let base = tempfile::tempdir().unwrap();
    let source = files(base.path());
    let input = snapshot(&source, Default::default()).unwrap();
    let bound = ContainerSeal::bind(source, input, live().unwrap().binding, 5, live).unwrap();
    assert!(matches!(
        check(bound, vec![("a", b"123"), ("b", b"456")], &[]),
        Err(Error::FileLimit)
    ));
}

#[test]
fn a_later_edit_of_an_input_invalidates_even_an_unrelated_output() {
    let base = tempfile::tempdir().unwrap();
    let path = base.path().join("read.txt");
    fs::write(&path, b"one").unwrap();
    let prior = seal(base.path());
    fs::write(&path, b"two").unwrap();
    assert!(
        check(
            prior,
            vec![("read.txt", b"one"), ("other", b"derived")],
            &[]
        )
        .is_err()
    );
}

#[test]
fn a_same_byte_substitution_after_preflight_invalidates_the_leaf() {
    let base = tempfile::tempdir().unwrap();
    let path = base.path().join("leaf");
    fs::write(&path, b"before").unwrap();
    let out = check(seal(base.path()), vec![("leaf", b"after")], &[]).unwrap();
    let (files, mut changes) = out.into_files();
    fs::rename(&path, base.path().join("moved")).unwrap();
    fs::write(&path, b"before").unwrap();
    assert!(matches!(
        changes.pop().unwrap().prepare(&files),
        Err(Error::FileConflict)
    ));
}

#[test]
fn output_from_another_receipt_cannot_be_substituted() {
    let base = tempfile::tempdir().unwrap();
    let digest = ContainerSeal::digest(&[("a".into(), vec![1])], &[]).unwrap();
    assert!(
        seal(base.path())
            .reconcile(
                vec![("a".into(), vec![2])],
                vec![],
                &digest,
                &StopToken::default(),
                live
            )
            .is_err()
    );
}

#[test]
fn losing_the_lease_before_publication_prevents_any_writes() {
    let base = tempfile::tempdir().unwrap();
    let data = vec![("a".into(), vec![1])];
    let digest = ContainerSeal::digest(&data, &[]).unwrap();
    let denied = seal(base.path()).reconcile(data, vec![], &digest, &StopToken::default(), || {
        let mut other = live()?;
        other.binding.operation_id = "replacement".into();
        Ok(other)
    });
    assert!(matches!(denied, Err(Error::Denied(Denial::Changed))));
}

#[test]
fn empty_directory_changes_are_never_acknowledged_as_published() {
    let base = tempfile::tempdir().unwrap();
    assert!(check(seal(base.path()), vec![], &["new"]).is_err());
    fs::create_dir(base.path().join("prior")).unwrap();
    assert!(check(seal(base.path()), vec![], &[]).is_err());
}

#[test]
fn a_hard_link_attached_during_execution_blocks_publication() {
    let base = tempfile::tempdir().unwrap();
    let project = base.path().join("project");
    fs::create_dir(&project).unwrap();
    fs::write(project.join("leaf"), b"original").unwrap();
    let issued = seal(&project);
    fs::hard_link(project.join("leaf"), base.path().join("other")).unwrap();
    assert!(check(issued, vec![("leaf", b"replacement")], &[]).is_err());
    assert_eq!(fs::read(base.path().join("other")).unwrap(), b"original");
}

#[test]
fn an_unobserved_junction_cannot_redirect_a_new_output() {
    use std::os::windows::process::CommandExt;
    use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
    let base = tempfile::tempdir().unwrap();
    let project = base.path().join("project");
    let other = base.path().join("other");
    fs::create_dir(&project).unwrap();
    fs::create_dir(&other).unwrap();
    let issued = seal(&project);
    let shell = Path::new(&std::env::var_os("SystemRoot").unwrap())
        .join("System32/WindowsPowerShell/v1.0/powershell.exe");
    let output=std::process::Command::new(shell).creation_flags(CREATE_NO_WINDOW)
        .args(["-NoProfile","-NonInteractive","-Command",
            "$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path $env:LINK -Target $env:DEST | Out-Null"])
        .env("LINK",project.join("added")).env("DEST",&other).output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(check(issued, vec![("added/file", b"outside")], &["added"]).is_err());
    assert!(fs::read_dir(&other).unwrap().next().is_none());
}
