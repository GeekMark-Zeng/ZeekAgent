#![cfg(windows)]

#[path = "files/container.rs"]
mod container;
#[path = "files/removal.rs"]
mod removal;
#[path = "files/source_copy.rs"]
mod source_copy;

use std::fs;
use std::io;
use std::path::Path;
use std::time::{Duration, SystemTime};

use zeekagent_sandbox::{Change, Error, FileRead, FileResult, Files, Mutation, TextEdit, TextPage};
use zeekagent_security::{
    Authority, AuthorizedAction, Binding, Decision, Denial, FileEffect, FileScope, PathTarget,
    PermissionLevel, ProposedAction, WriteAllowance,
};

fn live() -> io::Result<Authority> {
    Ok(Authority {
        binding: Binding {
            workspace_id: "work-a".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "operation".into(),
            database_generation: 1,
            run_generation: 1,
            permission_revision: 1,
            lease_token: "lease".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(60),
        automatic: PermissionLevel::WorkspaceFull,
        limits: Vec::new(),
    })
}

fn allow(action: &ProposedAction) -> AuthorizedAction {
    let Decision::Allow(grant) = live().unwrap().decide(action) else {
        panic!("Unexpected denial")
    };
    grant
}

fn files(root: &Path) -> Files {
    Files::open("work-a", root, &[], FileScope::default()).unwrap()
}

fn write(data: &str) -> Mutation {
    Mutation::Write {
        content: data.as_bytes().to_vec(),
        expected_digest: None,
    }
}

fn apply(worktree: &Files, key: &str, mutation: Mutation) -> Change {
    let command = worktree.prepare_mutation(key, mutation).unwrap();
    let grant = allow(command.action());
    command.apply(grant, live, |_, _, _| Ok(())).unwrap()
}

fn text(start_line: usize, max_lines: Option<usize>) -> FileRead {
    FileRead::Text {
        start_line,
        max_lines,
    }
}

fn read(worktree: &Files, key: &str, range: FileRead) -> TextPage {
    let request = worktree.prepare_read(key, range).unwrap();
    let grant = allow(request.action());
    let FileResult::Text(value) = request.read(grant, live).unwrap() else {
        panic!("Expected text")
    };
    value
}

fn edit(old: &str, new: &str) -> TextEdit {
    TextEdit {
        old_text: old.into(),
        new_text: new.into(),
        replace_all: false,
    }
}

#[test]
fn nested_test_files_can_be_created_from_an_empty_workspace() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let receipt = apply(&worktree, "tests/unit/spec.txt", write("test"));
    assert_eq!(receipt.created_parents, ["tests", "tests/unit"]);
    assert_eq!(fs::read(root.path().join(&receipt.path)).unwrap(), b"test");
    assert_eq!(
        receipt.after_digest.as_deref(),
        Some("sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08")
    );
    assert!(receipt.before_digest.is_none());
}

#[test]
fn a_commit_records_the_actual_before_and_after_images_once() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let path = "README.md";
    fs::write(root.path().join(path), b"first\r\nline").unwrap();
    let start = read(&worktree, path, text(1, None));
    let request = worktree
        .prepare_mutation(
            path,
            Mutation::Edit {
                expected_digest: start.digest.clone(),
                edits: vec![edit("first", "second"), edit("second", "third")],
            },
        )
        .unwrap();
    let grant = allow(request.action());
    let mut registered = false;
    let receipt = request
        .apply(grant, live, |change, before, after| {
            assert_eq!(change.before_digest.as_deref(), Some(start.digest.as_str()));
            assert_eq!(before, Some(&b"first\r\nline"[..]));
            assert_eq!(after, Some(&b"third\r\nline"[..]));
            registered = true;
            Ok(())
        })
        .unwrap();
    assert!(registered);
    assert_eq!(fs::read(root.path().join(path)).unwrap(), b"third\r\nline");
    assert_eq!(
        receipt.after_digest.unwrap(),
        read(&worktree, path, text(1, None)).digest
    );
    assert_eq!(fs::read_dir(root.path()).unwrap().count(), 1);
}

#[test]
fn read_receipts_preserve_one_based_original_line_numbers_and_raw_digest() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let content = "\u{feff}line-1\r\nline-2\rline-3\u{2028}line-4";
    fs::write(root.path().join("notes.md"), content).unwrap();
    let second = read(&worktree, "notes.md", text(2, Some(2)));
    assert_eq!(second.start_line, 2);
    assert_eq!(second.total_lines, 4);
    assert_eq!(second.next_line, Some(4));
    assert_eq!(second.text, "line-2\rline-3\u{2028}");
    let first = read(&worktree, "notes.md", text(1, Some(1)));
    assert_eq!(first.text, "line-1\r\n");
    assert_eq!(first.digest, second.digest);
}

#[test]
fn deleting_a_file_removes_only_the_verified_entry() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let created = apply(&worktree, "delete.txt", write("one"));
    let deleted = apply(
        &worktree,
        "delete.txt",
        Mutation::Delete {
            expected_digest: created.after_digest.unwrap(),
        },
    );
    assert!(deleted.after_digest.is_none());
    assert!(!root.path().join("delete.txt").exists());
}

#[test]
fn a_nonunique_later_edit_leaves_the_file_and_journal_unchanged() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let created = apply(&worktree, "edit.txt", write("ab"));
    let request = worktree
        .prepare_mutation(
            "edit.txt",
            Mutation::Edit {
                expected_digest: created.after_digest.unwrap(),
                edits: vec![edit("a", "b"), edit("b", "c")],
            },
        )
        .unwrap();
    let grant = allow(request.action());
    let result = request.apply(grant, live, |_, _, _| {
        panic!("Must not prepare a partial write")
    });
    assert!(matches!(
        result,
        Err(Error::EditConflict {
            index: 2,
            matches: 2
        })
    ));
    assert_eq!(fs::read(root.path().join("edit.txt")).unwrap(), b"ab");
}

#[test]
fn revocation_after_staging_prevents_publication_and_cleans_the_private_artifact() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let request = worktree
        .prepare_mutation("file.txt", write("hello"))
        .unwrap();
    let grant = allow(request.action());
    let mut count = 0;
    let result = request.apply(
        grant,
        || {
            count += 1;
            let mut current = live()?;
            if count >= 3 {
                current.binding.permission_revision += 1;
            }
            Ok(current)
        },
        |_, _, _| Ok(()),
    );
    assert!(matches!(result, Err(Error::Denied(Denial::Changed))));
    assert_eq!(fs::read_dir(root.path()).unwrap().count(), 0);
}

#[test]
fn an_existing_file_cannot_be_overwritten_by_an_unversioned_create() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let pending = worktree
        .prepare_mutation("item", write("candidate"))
        .unwrap();
    let grant = allow(pending.action());
    fs::write(root.path().join("item"), "real").unwrap();
    let result = pending.apply(grant, live, |_, _, _| panic!("Unexpected registration"));
    assert!(matches!(result, Err(Error::FileConflict)));
    assert_eq!(fs::read(root.path().join("item")).unwrap(), b"real");
}

#[test]
fn replacing_a_target_with_the_same_bytes_invalidates_the_prepared_edit() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let created = apply(&worktree, "source", write("old"));
    let request = worktree
        .prepare_mutation(
            "source",
            Mutation::Write {
                content: b"new".to_vec(),
                expected_digest: created.after_digest,
            },
        )
        .unwrap();
    let grant = allow(request.action());
    fs::rename(root.path().join("source"), root.path().join("other")).unwrap();
    fs::write(root.path().join("source"), b"old").unwrap();
    let result = request.apply(grant, live, |_, _, _| panic!("Unexpected registration"));
    assert!(matches!(result, Err(Error::FileConflict)));
    assert_eq!(fs::read(root.path().join("source")).unwrap(), b"old");
}

#[test]
fn link_aliases_and_unapproved_metadata_are_unreadable() {
    let base = tempfile::tempdir().unwrap();
    let root = base.path().join("workspace");
    fs::create_dir(&root).unwrap();
    let source = base.path().join("outside.txt");
    fs::write(&source, b"private").unwrap();
    fs::hard_link(&source, root.join("alias")).unwrap();
    for key in [
        "alias",
        "../outside.txt",
        "d:/elsewhere",
        ".Git/config",
        "alias::$DATA",
        "alias.",
    ] {
        assert!(
            files(&root).prepare_read(key, text(1, None)).is_err(),
            "{key}"
        );
    }
}

#[test]
fn a_project_configuration_is_never_a_regular_file_tool_target() {
    let root = tempfile::tempdir().unwrap();
    fs::create_dir(root.path().join(".zeek")).unwrap();
    fs::write(root.path().join(".zeek/config.yaml"), b"settings: {}").unwrap();
    let scope = files(root.path());
    assert!(
        scope
            .prepare_read(".zeek/config.yaml", text(1, None))
            .is_err()
    );
    assert!(
        scope
            .prepare_mutation(".ZeEk/agents.yaml", write("untrusted"))
            .is_err()
    );
}

#[test]
fn directory_results_and_direct_reads_respect_the_same_delegated_scope() {
    let root = tempfile::tempdir().unwrap();
    for name in ["allowed.md", "private.md"] {
        fs::write(root.path().join(name), name).unwrap();
    }
    let scope = FileScope::default()
        .restrict_read(vec![PathTarget::file("allowed.md").unwrap()])
        .restrict_write(
            vec![WriteAllowance {
                target: PathTarget::file("README.md").unwrap(),
                operations: vec![FileEffect::Create],
            }],
            vec![],
        );
    let worktree = Files::open("work-a", root.path(), &[], scope).unwrap();
    let request = worktree
        .prepare_read(".", FileRead::Directory { limit: 12 })
        .unwrap();
    let grant = allow(request.action());
    let FileResult::Directory { entries, .. } = request.read(grant, live).unwrap() else {
        panic!("Expected directory")
    };
    assert_eq!(entries.len(), 1);
    assert_eq!(entries[0].path, "allowed.md");
    assert!(matches!(
        worktree.prepare_read("private.md", text(1, None)),
        Err(Error::FileScope)
    ));
    assert!(matches!(
        worktree.prepare_mutation("other.md", write("x")),
        Err(Error::FileScope)
    ));
    apply(&worktree, "README.md", write("notes"));
}

#[test]
fn replacing_the_name_while_a_write_is_staged_does_not_overwrite_the_new_owner() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let old = apply(&worktree, "test.rs", write("old"));
    let request = worktree
        .prepare_mutation(
            "test.rs",
            Mutation::Write {
                content: b"new".to_vec(),
                expected_digest: old.after_digest,
            },
        )
        .unwrap();
    let grant = allow(request.action());
    let path = root.path().join("test.rs");
    let mut calls = 0;
    let result = request.apply(
        grant,
        || {
            calls += 1;
            if calls == 3 {
                fs::rename(&path, root.path().join("previous"))?;
                fs::write(&path, b"foreign")?;
            }
            live()
        },
        |_, _, _| Ok(()),
    );
    assert!(matches!(result, Err(Error::FileConflict)), "{result:?}");
    assert_eq!(fs::read(&path).unwrap(), b"foreign");
    assert_eq!(fs::read_dir(root.path()).unwrap().count(), 2);
}

#[test]
fn overlapping_updates_cannot_both_commit_from_a_single_version() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let old = apply(&worktree, "shared", write("old"));
    let edit = |data: &str| {
        worktree
            .prepare_mutation(
                "shared",
                Mutation::Write {
                    expected_digest: old.after_digest.clone(),
                    content: data.as_bytes().to_vec(),
                },
            )
            .unwrap()
    };
    let winner = edit("first");
    let other = edit("second");
    let grant = allow(winner.action());
    winner
        .apply(grant, live, |_, _, _| {
            let other_grant = allow(other.action());
            let result = other.apply(other_grant, live, |_, _, _| {
                panic!("Second writer must not obtain access")
            });
            assert!(matches!(result, Err(Error::FileConflict)), "{result:?}");
            Ok(())
        })
        .unwrap();
    assert_eq!(fs::read(root.path().join("shared")).unwrap(), b"first");
}

#[test]
fn a_conflict_during_parent_creation_retains_recovery_protection() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let request = worktree
        .prepare_mutation("tests/integration/file.py", write("example"))
        .unwrap();
    let grant = allow(request.action());
    let mut calls = 0;
    let result = request.apply(
        grant,
        || {
            calls += 1;
            if calls == 3 {
                return Err(io::Error::other("Owner not available"));
            }
            live()
        },
        |plan, _, _| {
            assert_eq!(plan.created_parents, ["tests", "tests/integration"]);
            Ok(())
        },
    );
    assert!(matches!(result, Err(Error::FileRecoveryRequired)));
    assert!(root.path().join("tests/integration").is_dir());
    assert!(!root.path().join("tests/integration/file.py").exists());
}

#[test]
fn binary_pagination_requires_the_digest_of_the_actual_bytes() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let bytes = [0xff, 0x80, 0x00, 1, 2];
    fs::write(root.path().join("data.bin"), bytes).unwrap();
    let read_bytes = |offset: usize, expected_digest: Option<String>| {
        let request = worktree
            .prepare_read(
                "data.bin",
                FileRead::Bytes {
                    offset,
                    max_bytes: 2,
                    expected_digest,
                },
            )
            .unwrap();
        let grant = allow(request.action());
        request.read(grant, live)
    };
    let FileResult::Bytes {
        bytes: part,
        digest,
        next_offset,
        ..
    } = read_bytes(0, None).unwrap()
    else {
        panic!()
    };
    assert_eq!(part, &bytes[..2]);
    assert_eq!(next_offset, Some(2));
    fs::write(root.path().join("data.bin"), b"other").unwrap();
    assert!(matches!(
        read_bytes(2, Some(digest)),
        Err(Error::FileConflict)
    ));
}

#[test]
fn working_tree_directory_junctions_cannot_redirect_file_tools() {
    use std::os::windows::process::CommandExt;
    use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
    let base = tempfile::tempdir().unwrap();
    let workspace = base.path().join("workspace");
    let external = base.path().join("outside");
    fs::create_dir(&workspace).unwrap();
    fs::create_dir(&external).unwrap();
    fs::write(external.join("private"), "private").unwrap();
    let shell = Path::new(&std::env::var_os("SystemRoot").unwrap())
        .join("System32/WindowsPowerShell/v1.0/powershell.exe");
    let result=std::process::Command::new(shell)
        .creation_flags(CREATE_NO_WINDOW)
        .args(["-NoProfile","-NonInteractive","-Command",
            "$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path $env:LINK -Target $env:DEST | Out-Null"])
        .env("LINK",workspace.join("alias")).env("DEST",&external).output().unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let worktree = files(&workspace);
    assert!(
        worktree
            .prepare_read("alias/private", text(1, None))
            .is_err()
    );
    assert!(
        worktree
            .prepare_mutation("alias/injected", write("denied"))
            .is_err()
    );
    assert_eq!(fs::read_dir(external).unwrap().count(), 1);
}

#[test]
fn a_byte_offset_beyond_end_of_file_is_invalid() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    fs::write(root.path().join("text.txt"), b"one").unwrap();
    let request = worktree
        .prepare_read(
            "text.txt",
            FileRead::Bytes {
                offset: 4,
                max_bytes: 1,
                expected_digest: None,
            },
        )
        .unwrap();
    let grant = allow(request.action());
    assert!(matches!(request.read(grant, live), Err(Error::Invalid(_))));
}

#[test]
fn binary_results_use_canonical_base64_and_byte_offsets() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    let change = apply(
        &worktree,
        "test.bin",
        Mutation::base64("AQIDBA==", None).unwrap(),
    );
    let request = worktree
        .prepare_read(
            "test.bin",
            FileRead::Bytes {
                offset: 1,
                max_bytes: 2,
                expected_digest: change.after_digest,
            },
        )
        .unwrap();
    let grant = allow(request.action());
    let json = serde_json::to_value(request.read(grant, live).unwrap()).unwrap();
    assert_eq!(json["content"], "AgM=");
    assert_eq!(json["encoding"], "base64");
    assert_eq!(json["offset"], 1);
    assert_eq!(json["byte_length"], 4);
    assert_eq!(json["next_offset"], 3);
}

#[test]
fn malformed_or_ambiguous_base64_does_not_authorize_content() {
    for input in ["AQI", " AQI=", "AX==", "AAA==", "_-xx"] {
        assert!(Mutation::base64(input, None).is_err(), "{input}");
    }
}

#[test]
fn directory_pagination_keeps_the_existing_upper_bound() {
    let root = tempfile::tempdir().unwrap();
    let worktree = files(root.path());
    assert!(matches!(
        worktree.prepare_read(".", FileRead::Directory { limit: 1001 }),
        Err(Error::FileLimit)
    ));
}

fn search(
    worktree: &Files,
    path: &str,
    query: zeekagent_sandbox::SearchQuery,
    limit: usize,
) -> zeekagent_sandbox::SearchResult {
    let command = worktree.prepare_search(path, query, limit).unwrap();
    let grant = allow(command.action());
    command
        .search(grant, &zeekagent_sandbox::StopToken::default(), live)
        .unwrap()
}

#[test]
fn path_search_honors_nested_gitignore_and_explicit_reinclusion() {
    use zeekagent_sandbox::{SearchQuery, SearchResult};
    let base = tempfile::tempdir().unwrap();
    let root = base.path();
    fs::create_dir_all(root.join("src/ignored")).unwrap();
    fs::write(root.join(".gitignore"), "ignored/\n*.txt\n").unwrap();
    fs::write(root.join("src/.gitignore"), "!public.txt\n").unwrap();
    for name in ["src/read.txt", "src/public.txt", "src/ignored/secret.txt"] {
        fs::write(root.join(name), name).unwrap();
    }
    let query = SearchQuery::Files {
        pattern: "**/*.txt".into(),
    };
    let SearchResult::Files { paths, truncated } = search(&files(root), "src", query, 5) else {
        panic!()
    };
    assert_eq!(paths, ["src/public.txt"]);
    assert!(!truncated);
}

#[test]
fn content_search_filters_at_the_file_scope_before_matching() {
    use zeekagent_sandbox::{SearchQuery, SearchResult};
    let base = tempfile::tempdir().unwrap();
    fs::create_dir(base.path().join("docs")).unwrap();
    fs::write(base.path().join("docs/note.md"), "hello\r\nTest-42\r\n").unwrap();
    fs::write(base.path().join("secret.md"), "Test-42").unwrap();
    let scope = FileScope::default().restrict_read(vec![PathTarget::file("docs/note.md").unwrap()]);
    let worktree = Files::open("work-a", base.path(), &[], scope).unwrap();
    let query = SearchQuery::Content {
        pattern: r"test-\d+".into(),
        regex: true,
        case_sensitive: false,
    };
    let SearchResult::Content {
        matches,
        truncated,
        eligible_files,
        ..
    } = search(&worktree, ".", query, 5)
    else {
        panic!()
    };
    assert!(!truncated);
    assert_eq!(eligible_files, 1);
    assert_eq!(matches.len(), 1);
    assert_eq!(matches[0].path, "docs/note.md");
    assert_eq!(matches[0].line_number, 2);
    assert_eq!(matches[0].text, "Test-42");
}

#[test]
fn literal_search_of_a_single_file_respects_output_limits() {
    use zeekagent_sandbox::{SearchQuery, SearchResult};
    let base = tempfile::tempdir().unwrap();
    fs::write(base.path().join("one"), "ab\n.*\n.*\n").unwrap();
    fs::write(base.path().join("other"), ".*").unwrap();
    let query = SearchQuery::Content {
        pattern: ".*".into(),
        regex: false,
        case_sensitive: true,
    };
    let SearchResult::Content {
        matches,
        truncated,
        eligible_files,
        ..
    } = search(&files(base.path()), "one", query, 1)
    else {
        panic!()
    };
    assert_eq!(matches.len(), 1);
    assert!(truncated);
    assert_eq!(eligible_files, 1);
    assert_eq!(matches[0].line_number, 2);
}

#[test]
fn stale_search_grants_return_no_partial_matches() {
    use zeekagent_sandbox::{SearchQuery, StopToken};
    let base = tempfile::tempdir().unwrap();
    fs::write(base.path().join("one"), "private").unwrap();
    let query = SearchQuery::Content {
        pattern: "private".into(),
        regex: false,
        case_sensitive: true,
    };
    let request = files(base.path()).prepare_search(".", query, 1).unwrap();
    let grant = allow(request.action());
    let mut count = 0;
    let result = request.search(grant, &StopToken::default(), || {
        count += 1;
        let mut now = live()?;
        if count >= 3 {
            now.binding.permission_revision += 1;
        }
        Ok(now)
    });
    assert!(matches!(result, Err(Error::Denied(Denial::Changed))));
}

#[test]
fn a_registered_directory_identity_cannot_be_rebound_to_a_new_directory() {
    let base = tempfile::tempdir().unwrap();
    let root = base.path().join("registered");
    fs::create_dir(&root).unwrap();
    let owner = files(&root).identity();
    fs::rename(&root, base.path().join("old")).unwrap();
    fs::create_dir(&root).unwrap();
    assert!(matches!(
        files(&root).require_identity(owner),
        Err(Error::FileConflict)
    ));
}

fn snapshot(
    worktree: &Files,
    settings: zeekagent_sandbox::CaptureSettings,
) -> zeekagent_sandbox::Result<zeekagent_sandbox::FrozenInputs> {
    let prepared = worktree.prepare_snapshot(settings)?;
    let grant = allow(prepared.action());
    prepared.capture(grant, &zeekagent_sandbox::StopToken::default(), live)
}

#[test]
fn an_explicit_empty_validation_view_does_not_traverse_any_project_input() {
    let base = tempfile::tempdir().unwrap();
    fs::create_dir(base.path().join("subdir")).unwrap();
    fs::write(base.path().join("subdir/large.txt"), b"outside this probe").unwrap();
    let tree = files(base.path());
    let inputs = tree.input_targets(&[]).unwrap();
    assert!(inputs.as_ref().is_some_and(Vec::is_empty));
    let settings = zeekagent_sandbox::CaptureSettings {
        inputs,
        max_file_bytes: 1,
        ..Default::default()
    };
    assert!(tree.prepare_browser_snapshot(settings.clone()).is_err());
    let frozen = snapshot(&tree, settings).unwrap();
    assert!(frozen.manifest().files.is_empty());
    assert!(frozen.manifest().directories.is_empty());
    assert!(tree.input_targets(&[".".to_owned()]).unwrap().is_none());
}

#[test]
fn the_manifest_matches_the_current_26_canonical_byte_digest() {
    let base = tempfile::tempdir().unwrap();
    let root = base.path();
    for dir in ["lib", "empty"] {
        fs::create_dir(root.join(dir)).unwrap();
    }
    fs::write(root.join("run.cmd"), b"hello").unwrap();
    fs::write(root.join("lib/helpers.js"), b"1").unwrap();
    fs::write(root.join("a.py"), b"alpha\n").unwrap();
    let result = snapshot(&files(root), Default::default()).unwrap();
    // Computed with current-26 FileManifest.canonical_bytes and content_digest.
    assert_eq!(
        result.digest(),
        "sha256:4570be5fb121f4561f860ad45c7c7e804c5083297da51c861b58adb05d16a8f5"
    );
}

#[test]
fn the_input_snapshot_omits_sensitive_files_and_configured_exclusions() {
    let base = tempfile::tempdir().unwrap();
    let root = base.path();
    fs::create_dir_all(root.join("node_modules/client")).unwrap();
    for key in [
        ".env",
        ".ENV.local",
        "credentials.json",
        "secret.p12",
        "node_modules/client/test.txt",
        "extra.txt",
        ".env.example",
    ] {
        fs::write(root.join(key), b"test marker").unwrap();
    }
    let result = snapshot(
        &files(root),
        zeekagent_sandbox::CaptureSettings {
            exclude: vec!["extra.txt".into()],
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(result.manifest().files.len(), 1);
    assert_eq!(result.manifest().files[0].path, ".env.example");
    assert!(result.manifest().directories.is_empty());
}

#[test]
fn an_explicit_missing_input_prevents_verification() {
    let base = tempfile::tempdir().unwrap();
    let result = snapshot(
        &files(base.path()),
        zeekagent_sandbox::CaptureSettings {
            inputs: Some(vec![PathTarget::file("missing.md").unwrap()]),
            ..Default::default()
        },
    );
    assert!(matches!(result, Err(Error::FileScope)));
}

#[test]
fn a_child_cannot_turn_a_file_grant_into_a_subtree_grant() {
    let base = tempfile::tempdir().unwrap();
    fs::create_dir(base.path().join("docs")).unwrap();
    fs::write(base.path().join("docs/visible"), b"public").unwrap();
    let scope = FileScope::default().restrict_read(vec![PathTarget::file("docs/visible").unwrap()]);
    let worktree = Files::open("work-a", base.path(), &[], scope).unwrap();
    let result = snapshot(
        &worktree,
        zeekagent_sandbox::CaptureSettings {
            inputs: Some(vec![PathTarget::subtree("docs").unwrap()]),
            ..Default::default()
        },
    );
    assert!(matches!(result, Err(Error::FileScope)));
}

#[test]
fn changed_input_bytes_cannot_be_hidden_by_unchanged_size() {
    let base = tempfile::tempdir().unwrap();
    let file = base.path().join("input.txt");
    fs::write(&file, b"before").unwrap();
    let command = files(base.path())
        .prepare_snapshot(zeekagent_sandbox::CaptureSettings {
            attempts: 1,
            ..Default::default()
        })
        .unwrap();
    let grant = allow(command.action());
    let mut count = 0;
    let result = command.capture(grant, &zeekagent_sandbox::StopToken::default(), || {
        count += 1;
        if count == 5 {
            fs::write(&file, b"second")?;
        }
        live()
    });
    assert!(matches!(result, Err(Error::FileConflict)));
}

#[test]
fn browser_resources_use_the_declared_copy_with_the_exact_logical_name() {
    let base = tempfile::tempdir().unwrap();
    let page = base.path().join("page.html");
    fs::write(&page, b"frozen").unwrap();
    fs::write(base.path().join("private.txt"), b"not declared").unwrap();
    let source = files(base.path())
        .prepare_browser_snapshot(zeekagent_sandbox::CaptureSettings {
            inputs: Some(vec![PathTarget::file("page.html").unwrap()]),
            ..Default::default()
        })
        .unwrap();
    let grant = allow(source.action());
    let frozen = source
        .capture(grant, &zeekagent_sandbox::StopToken::default(), live)
        .unwrap();
    fs::write(page, b"edited").unwrap();
    let mut owner = live().unwrap().binding;
    owner.operation_id = "browser action".into();
    assert_eq!(
        frozen.browser_resource(&owner, "page.html").unwrap(),
        b"frozen"
    );
    for path in [
        "private.txt",
        "PAGE.HTML",
        "./page.html",
        "../page.html",
        "page.html:extra",
    ] {
        assert!(matches!(
            frozen.browser_resource(&owner, path),
            Err(Error::FileScope)
        ));
    }
}

#[test]
fn a_browser_session_cannot_redeem_snapshot_bytes_after_a_permission_change() {
    let base = tempfile::tempdir().unwrap();
    fs::write(base.path().join("page.html"), b"frozen").unwrap();
    let source = files(base.path())
        .prepare_browser_snapshot(Default::default())
        .unwrap();
    let grant = allow(source.action());
    let frozen = source
        .capture(grant, &zeekagent_sandbox::StopToken::default(), live)
        .unwrap();
    let mut owner = live().unwrap().binding;
    owner.permission_revision += 1;
    assert!(matches!(
        frozen.browser_resource(&owner, "page.html"),
        Err(Error::Denied(Denial::Changed))
    ));
}

#[test]
fn blob_publishing_uses_only_the_verified_captured_bytes_in_manifest_order() {
    let base = tempfile::tempdir().unwrap();
    fs::write(base.path().join("b.md"), b"old").unwrap();
    fs::write(base.path().join("a.py"), [0xff, 0x01]).unwrap();
    let frozen = snapshot(&files(base.path()), Default::default()).unwrap();
    fs::write(base.path().join("b.md"), b"new").unwrap();
    let mut received = Vec::new();
    frozen
        .visit_files(&live().unwrap().binding, |entry, bytes| {
            received.push((entry.path.clone(), bytes.to_vec()));
            Ok(())
        })
        .unwrap();
    assert_eq!(
        received,
        [
            ("a.py".into(), vec![0xff, 0x01]),
            ("b.md".into(), b"old".to_vec())
        ]
    );
}

#[test]
fn blob_publishing_cannot_cross_a_database_restore_boundary() {
    let base = tempfile::tempdir().unwrap();
    fs::write(base.path().join("notes"), b"private").unwrap();
    let frozen = snapshot(&files(base.path()), Default::default()).unwrap();
    let mut owner = live().unwrap().binding;
    owner.database_generation += 1;
    let result = frozen.visit_files(&owner, |_, _| panic!("Unexpected content"));
    assert!(matches!(result, Err(Error::Denied(Denial::Changed))));
}

#[test]
fn a_directory_stays_pinned_through_the_last_authority_check() {
    let base = tempfile::tempdir().unwrap();
    let folder = base.path().join("docs");
    fs::create_dir(&folder).unwrap();
    fs::write(folder.join("real.txt"), "verified").unwrap();
    let prepared = files(base.path())
        .prepare_read("docs", FileRead::Directory { limit: 10 })
        .unwrap();
    let grant = allow(prepared.action());
    let result = prepared
        .read(grant, || {
            if fs::rename(&folder, base.path().join("old")).is_ok() {
                fs::create_dir(&folder)?;
                fs::write(folder.join("unapproved.txt"), "swapped")?;
            }
            live()
        })
        .unwrap();
    let FileResult::Directory { entries, .. } = result else {
        panic!("expected a directory")
    };
    assert_eq!(entries[0].path, "docs/real.txt");
}
