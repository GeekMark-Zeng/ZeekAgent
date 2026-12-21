use zeekagent_security::{FileEffect, FileScope, PathTarget, WriteAllowance};

fn subtree(path: &str) -> PathTarget {
    PathTarget::subtree(path).unwrap()
}

fn file(path: &str) -> PathTarget {
    PathTarget::file(path).unwrap()
}

#[test]
fn delegates_can_read_only_the_intersection_of_exact_and_subtree_targets() {
    let scope = FileScope::default()
        .restrict_read(vec![subtree("docs"), file("notes.md")])
        .restrict_read(vec![file("docs/offline-upgrade.md"), file("src/main.rs")]);
    assert!(scope.visible_directory("docs"));
    assert!(scope.readable("docs/offline-upgrade.md"));
    for path in [
        "docs/private.md",
        "src/main.rs",
        "notes.md",
        "docs/../notes.md",
    ] {
        assert!(!scope.readable(path));
    }
}

#[test]
fn conflicting_read_grants_do_not_reveal_a_common_ancestor() {
    let scope = FileScope::default()
        .restrict_read(vec![file("private/file.txt")])
        .restrict_read(vec![file("private/other.txt")]);
    assert!(!scope.visible_directory("private"));
}

#[test]
fn a_scoped_file_grant_cannot_create_siblings_or_expand_into_a_directory() {
    let scope = FileScope::default().restrict_write(
        vec![WriteAllowance {
            target: file("tests/spec.rs"),
            operations: vec![FileEffect::Create],
        }],
        vec![],
    );
    assert!(scope.writable("tests/spec.rs", FileEffect::Create, false));
    assert!(!scope.writable("tests/spec.rs", FileEffect::Write, false));
    assert!(!scope.writable("tests/spec.rs", FileEffect::Create, true));
    assert!(!scope.writable("tests/other.rs", FileEffect::Create, false));
}

#[test]
fn recursive_deletion_cannot_erase_a_case_variant_of_a_denied_file() {
    let scope = FileScope::default().restrict_write(
        vec![WriteAllowance {
            target: subtree("src"),
            operations: vec![FileEffect::Delete],
        }],
        vec![file("SRC/KEEP.txt")],
    );
    assert!(!scope.writable("src/keep.txt", FileEffect::Delete, false));
    assert!(!scope.writable("src", FileEffect::Delete, true));
    assert!(scope.writable("src/erase.txt", FileEffect::Delete, false));
}

#[test]
fn an_empty_write_allowlist_cannot_be_broadened_by_a_child() {
    let scope = FileScope::default()
        .restrict_write(vec![], vec![])
        .restrict_write(
            vec![WriteAllowance {
                target: file("README.md"),
                operations: vec![FileEffect::Create],
            }],
            vec![],
        );
    assert!(!scope.writable("README.md", FileEffect::Create, false));
}

#[test]
fn scope_names_are_logical_workspace_keys() {
    for path in [
        "",
        "/",
        "./x",
        "../x",
        "x//y",
        "d:/x",
        "d:x",
        "a:b",
        r"a\b",
        ".GiT/config",
        "*.js",
        "[a]",
    ] {
        assert!(PathTarget::file(path).is_err(), "{path}");
    }
    assert!(FileScope::default().readable("app/[id]/page.tsx"));
}
