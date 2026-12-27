use super::*;
use sha2::{Digest, Sha256};
use zeekagent_sandbox::MAX_FILE_BYTES;

const DATA: &[u8] = b"\xef\xbb\xbfraw\r\n\0\xff";
fn digest(data: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(data)))
}
fn copy(source: &str, expected: Option<String>) -> Mutation {
    Mutation::Copy {
        source_path: source.to_owned(),
        source_digest: digest(DATA),
        expected_digest: expected,
        max_bytes: MAX_FILE_BYTES,
    }
}

#[test]
fn source_copy_registers_exact_binary_images_before_one_versioned_replacement() {
    let root = tempfile::tempdir().unwrap();
    fs::write(root.path().join("source"), DATA).unwrap();
    fs::write(root.path().join("dest"), b"old").unwrap();
    let tree = files(root.path());
    assert!(tree.prepare_mutation("dest", copy("source", None)).is_err());
    let plan = tree
        .prepare_mutation("dest", copy("source", Some(digest(b"old"))))
        .unwrap();
    let permit = allow(plan.action());
    let change = plan
        .apply(permit, live, |plan, before, after| {
            assert_eq!(plan.path, "dest");
            assert_eq!(before, Some(b"old".as_slice()));
            assert_eq!(after, Some(DATA));
            assert_eq!(fs::read(root.path().join("dest"))?, b"old");
            Ok(())
        })
        .unwrap();
    assert_eq!(change.after_digest, Some(digest(DATA)));
    assert_eq!(fs::read(root.path().join("dest")).unwrap(), DATA);
    assert_eq!(fs::read(root.path().join("source")).unwrap(), DATA);
}

#[test]
fn same_bytes_at_a_replaced_source_do_not_redeem_the_old_approval() {
    let root = tempfile::tempdir().unwrap();
    let source = root.path().join("source");
    fs::write(&source, DATA).unwrap();
    let tree = files(root.path());
    let plan = tree.prepare_mutation("dest", copy("source", None)).unwrap();
    let permit = allow(plan.action());
    fs::rename(&source, root.path().join("retired")).unwrap();
    fs::write(&source, DATA).unwrap();
    let fresh = tree.prepare_mutation("dest", copy("source", None)).unwrap();
    assert_ne!(plan.action().fingerprint, fresh.action().fingerprint);
    let result = plan.apply(permit, live, |_, _, _| {
        panic!("Stale bytes were registered")
    });
    assert!(matches!(result, Err(Error::FileConflict)));
    assert!(!root.path().join("dest").exists());
}

#[test]
fn the_source_stays_pinned_until_atomic_publication() {
    let root = tempfile::tempdir().unwrap();
    let source = root.path().join("source");
    fs::write(&source, DATA).unwrap();
    let plan = files(root.path())
        .prepare_mutation("dest", copy("source", None))
        .unwrap();
    let permit = allow(plan.action());
    plan.apply(permit, live, |_, _, _| {
        assert!(fs::write(&source, b"new bytes").is_err());
        assert!(fs::rename(&source, root.path().join("elsewhere")).is_err());
        Ok(())
    })
    .unwrap();
    assert_eq!(fs::read(root.path().join("dest")).unwrap(), DATA);
}

#[test]
fn source_and_destination_scopes_are_independent_requirements() {
    let root = tempfile::tempdir().unwrap();
    fs::write(root.path().join("source"), DATA).unwrap();
    for restricted in [
        FileScope::default().restrict_read(vec![PathTarget::file("dest").unwrap()]),
        FileScope::default().deny_writes(vec![PathTarget::file("dest").unwrap()]),
    ] {
        let tree = Files::open("work-a", root.path(), &[], restricted).unwrap();
        assert!(matches!(
            tree.prepare_mutation("dest", copy("source", None)),
            Err(Error::FileScope)
        ));
    }
}

#[test]
fn a_source_cannot_follow_an_alias_or_escape_the_permitted_directory() {
    let temp = tempfile::tempdir().unwrap();
    let inside = temp.path().join("work");
    fs::create_dir(&inside).unwrap();
    fs::write(temp.path().join("outside"), DATA).unwrap();
    fs::hard_link(temp.path().join("outside"), inside.join("alias")).unwrap();
    let tree = files(&inside);
    for path in [
        "alias",
        "../outside",
        ".git/HEAD",
        ".zeek/config",
        "DEST",
        "C:/elsewhere",
    ] {
        assert!(
            tree.prepare_mutation("dest", copy(path, None)).is_err(),
            "{path}"
        );
    }
}

#[test]
fn a_lower_copy_limit_and_a_wrong_digest_fail_before_any_registration() {
    let root = tempfile::tempdir().unwrap();
    fs::write(root.path().join("source"), DATA).unwrap();
    for (max_bytes, source_digest) in [
        (DATA.len() - 1, digest(DATA)),
        (MAX_FILE_BYTES, digest(b"old")),
    ] {
        let stale = Mutation::Copy {
            source_path: "source".into(),
            source_digest,
            expected_digest: None,
            max_bytes,
        };
        assert!(files(root.path()).prepare_mutation("dest", stale).is_err());
    }
    assert!(!root.path().join("dest").exists());
}

#[test]
fn interrupted_registration_or_revocation_prevents_the_destination_from_becoming_visible() {
    let root = tempfile::tempdir().unwrap();
    fs::write(root.path().join("source"), DATA).unwrap();
    let tree = files(root.path());
    let destination = root.path().join("dest");
    for interrupted in [false, true] {
        let plan = tree.prepare_mutation("dest", copy("source", None)).unwrap();
        let permit = allow(plan.action());
        let staged = std::cell::Cell::new(false);
        let outcome = plan.apply(
            permit,
            || {
                let mut grant = live()?;
                if staged.get() {
                    grant.binding.permission_revision += 1;
                }
                Ok(grant)
            },
            |_, _, _| {
                if interrupted {
                    return Err(io::Error::other("record interrupted"));
                }
                staged.set(true);
                Ok(())
            },
        );
        assert!(outcome.is_err());
        assert!(!destination.exists());
    }
}
