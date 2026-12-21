use super::*;
use zeekagent_sandbox::{FrozenInputs, StopToken};

// Digest of the sorted current-26 {path,state} objects using the original
// canonical JSON serializer, including null directory metadata.
const DIGEST: &str = "sha256:4dc05b41a4bb6463252480c3d818ca2b6de221695230ba03c15dcd0445177421";
fn staged() -> (tempfile::TempDir, Files, FrozenInputs) {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path();
    fs::create_dir_all(path.join("bundle/lib")).unwrap();
    fs::write(path.join("bundle/lib/chart.txt"), b"chart").unwrap();
    fs::write(path.join("bundle/alpha.txt"), b"A").unwrap();
    fs::write(path.join("outside.txt"), b"preserve").unwrap();
    let tree = files(path);
    let view = snapshot(&tree, Default::default()).unwrap();
    (dir, tree, view)
}

#[test]
fn removes_only_the_exact_frozen_subtree_in_reverse_order() {
    let (temp, tree, view) = staged();
    let task = tree
        .prepare_removal("bundle", Some(DIGEST), view.manifest())
        .unwrap();
    assert_eq!(task.entries(), 4);
    let permit = allow(task.action());
    task.apply(permit, view.manifest(), &StopToken::default(), live)
        .unwrap();
    assert!(!temp.path().join("bundle").exists());
    assert_eq!(
        fs::read(temp.path().join("outside.txt")).unwrap(),
        b"preserve"
    );
}

#[test]
fn same_size_edits_cause_a_conflict_before_the_first_effect() {
    let (temp, tree, view) = staged();
    let task = tree
        .prepare_removal("bundle", None, view.manifest())
        .unwrap();
    let permit = allow(task.action());
    fs::write(temp.path().join("bundle/alpha.txt"), b"B").unwrap();
    assert!(matches!(
        task.apply(permit, view.manifest(), &StopToken::default(), live),
        Err(Error::FileConflict)
    ));
    assert_eq!(
        fs::read(temp.path().join("bundle/lib/chart.txt")).unwrap(),
        b"chart"
    );
}

#[test]
fn unlisted_files_block_the_entire_deletion() {
    let (temp, tree, _) = staged();
    fs::write(temp.path().join("bundle/.env"), b"protected").unwrap();
    let view = snapshot(&tree, Default::default()).unwrap();
    let task = tree
        .prepare_removal("bundle", None, view.manifest())
        .unwrap();
    let permit = allow(task.action());
    assert!(matches!(
        task.apply(permit, view.manifest(), &StopToken::default(), live),
        Err(Error::FileScope)
    ));
    assert_eq!(
        fs::read(temp.path().join("bundle/.env")).unwrap(),
        b"protected"
    );
    assert!(temp.path().join("bundle/lib/chart.txt").exists());
}

#[test]
fn an_aliased_directory_cannot_hide_a_shared_leaf() {
    let (temp, tree, view) = staged();
    let task = tree
        .prepare_removal("bundle", None, view.manifest())
        .unwrap();
    let permit = allow(task.action());
    fs::hard_link(
        temp.path().join("bundle/lib/chart.txt"),
        temp.path().join("held.txt"),
    )
    .unwrap();
    assert!(
        task.apply(permit, view.manifest(), &StopToken::default(), live)
            .is_err()
    );
    assert_eq!(fs::read(temp.path().join("held.txt")).unwrap(), b"chart");
    assert!(temp.path().join("bundle/lib/chart.txt").exists());
}

#[test]
fn a_revocation_after_one_removal_requires_recovery() {
    let (temp, tree, view) = staged();
    let task = tree
        .prepare_removal("bundle", None, view.manifest())
        .unwrap();
    let permit = allow(task.action());
    let mut check = 0;
    let result = task.apply(permit, view.manifest(), &StopToken::default(), || {
        check += 1;
        let mut current = live()?;
        if check >= 3 {
            current.binding.permission_revision += 1
        }
        Ok(current)
    });
    assert!(
        matches!(result, Err(Error::FileRecoveryRequired)),
        "{result:?}"
    );
    assert_eq!(
        fs::read(temp.path().join("bundle/alpha.txt")).unwrap(),
        b"A"
    );
    assert!(!temp.path().join("bundle/lib/chart.txt").exists());
}

#[test]
fn a_reserved_child_blocks_removing_its_parent_and_the_root_is_never_eligible() {
    let (temp, tree, view) = staged();
    assert!(tree.prepare_removal(".", None, view.manifest()).is_err());
    let scope =
        FileScope::default().deny_writes(vec![PathTarget::file("bundle/alpha.txt").unwrap()]);
    let restricted = Files::open("work-a", temp.path(), &[], scope).unwrap();
    assert!(
        restricted
            .prepare_removal("bundle", None, view.manifest())
            .is_err()
    );
}
