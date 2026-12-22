use super::{
    tests::{git, repo},
    *,
};
use crate::{Error, Result, StopToken};
use std::time::SystemTime;
use zeekagent_security::{Authority, Binding, Decision, PathTarget, PermissionLevel};

fn prepare(root: &Path, tool: &str, args: Value, scope: &FileScope) -> Result<Prepared> {
    let identity = Files::open("workspace", root, &[], scope.clone())?.identity();
    Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope,
    }
    .prepare(tool, &args, true)
}

fn action(root: &Path, tool: &str, args: Value) -> Prepared {
    prepare(root, tool, args, &FileScope::default()).unwrap()
}

fn sync(root: &Path, tool: &str, args: Value) -> Prepared {
    let identity = Files::open("workspace", root, &[], FileScope::default())
        .unwrap()
        .identity();
    let observed = run(action(root, tool, args.clone())).unwrap();
    Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope: &FileScope::default(),
    }
    .sync(
        tool,
        &args,
        observed["remote_head"].as_str().unwrap(),
        Some(true),
    )
    .unwrap()
}

fn auth() -> Authority {
    Authority {
        binding: Binding {
            workspace_id: "workspace".into(),
            session_id: "session".into(),
            run_id: "run".into(),
            operation_id: "op".into(),
            database_generation: 1,
            run_generation: 1,
            permission_revision: 1,
            lease_token: "l".into(),
        },
        expires_at: SystemTime::now() + Duration::from_secs(90),
        automatic: PermissionLevel::Full,
        limits: vec![],
    }
}

fn run(prepared: Prepared) -> Result<Value> {
    let auth = auth();
    let Decision::Allow(grant) = auth.decide(prepared.action()) else {
        panic!("Expected a grant")
    };
    prepared.execute(grant, &StopToken::default(), || Ok(auth.clone()))
}

fn branch(root: &Path) -> String {
    fs::read_to_string(root.join(".git/HEAD"))
        .unwrap()
        .trim_end()
        .strip_prefix("ref: refs/heads/")
        .unwrap()
        .into()
}

fn commit(root: &Path) -> Prepared {
    action(
        root,
        "git_commit",
        json!({"expected_head":"unborn","branch":branch(root),"message":"First commit"}),
    )
}

fn staged() -> TempDir {
    let root = repo();
    fs::write(root.path().join("a"), b"first\n").unwrap();
    git(root.path(), &["add", "a"]);
    root
}

#[test]
fn commit_uses_reviewed_staging_and_leaves_local_modifications_intact() {
    let dir = staged();
    let root = dir.path();
    let request = commit(root);
    let index = fs::read(root.join(".git/index")).unwrap();
    fs::write(root.join("a"), b"unsaved\n").unwrap();
    let value = run(request).unwrap();
    assert_eq!(value["operation_id"], "op");
    assert_eq!(fs::read(root.join(".git/index")).unwrap(), index);
    assert_eq!(fs::read(root.join("a")).unwrap(), b"unsaved\n");
    git(root, &["fsck", "--no-progress"]);
    let log = run(action(
        root,
        "git_log",
        json!({"expected_head":value["head"]}),
    ))
    .unwrap();
    assert_eq!(log["commits"][0]["subject"], "First commit");
    let diff = run(action(root, "git_diff", json!({"path":"a"}))).unwrap();
    assert!(
        diff["diff"].as_str().unwrap().contains("-first\n+unsaved"),
        "{diff}"
    );
}

#[test]
fn replacing_the_approved_index_does_not_make_a_commit() {
    let dir = staged();
    let root = dir.path();
    let request = commit(root);
    fs::write(root.join("a"), b"replacement\n").unwrap();
    git(root, &["add", "a"]);
    assert!(matches!(run(request), Err(Error::FileConflict)));
    assert!(!root.join(".git/refs/heads").join(branch(root)).exists());
}

#[test]
fn authorizing_a_file_does_not_authorize_listing_a_directory_of_the_same_name() {
    let dir = repo();
    let root = dir.path();
    let scope = FileScope::default().restrict_read(vec![PathTarget::file("a").unwrap()]);
    fs::create_dir(root.join("a")).unwrap();
    fs::write(root.join("a/hidden"), b"private").unwrap();
    assert!(matches!(
        prepare(root, "git_status", json!({"path":"a"}), &scope),
        Err(Error::FileScope)
    ));
}

#[test]
fn restricted_status_does_not_include_siblings_or_service_data() {
    let dir = staged();
    let root = dir.path();
    fs::write(root.join("other"), b"not authorized").unwrap();
    fs::create_dir(root.join(".zeek")).unwrap();
    fs::write(root.join(".zeek/config"), b"protected").unwrap();
    let scope = FileScope::default().restrict_read(vec![PathTarget::file("a").unwrap()]);
    assert!(matches!(
        prepare(root, "git_status", json!({}), &scope),
        Err(Error::FileScope)
    ));
    let result = run(prepare(root, "git_status", json!({"path":"a"}), &scope).unwrap()).unwrap();
    assert_eq!(result["entries"], json!([{"path":"a","status":"A "}]));
    let all = run(action(root, "git_status", json!({}))).unwrap();
    assert_eq!(all["entries"].as_array().unwrap().len(), 2, "{all}");
}

#[test]
fn dropping_authority_before_publication_does_not_move_the_branch() {
    let dir = staged();
    let root = dir.path();
    let prepared = commit(root);
    let mut current = auth();
    let Decision::Allow(grant) = current.decide(prepared.action()) else {
        panic!("Expected a grant")
    };
    let mut checks = 0;
    let result = prepared.execute(grant, &StopToken::default(), || {
        checks += 1;
        if checks > 1 {
            current.binding.permission_revision += 1;
        }
        Ok(current.clone())
    });
    assert!(matches!(result, Err(Error::FileScope)));
    assert!(!root.join(".git/refs/heads").join(branch(root)).exists());
}

#[test]
fn a_private_local_repository_is_never_offered_for_approval() {
    let source = staged();
    let root = source.path();
    let remote = tempfile::tempdir().unwrap();
    let bare = remote.path().join("local.git");
    git(
        remote.path(),
        &["init", "--bare", "-q", bare.to_str().unwrap()],
    );
    git(root, &["remote", "add", "origin", bare.to_str().unwrap()]);
    let head = run(commit(root)).unwrap()["head"].clone();
    let request = json!({"branch":branch(root),"expected_head":head,"remote":"origin"});
    let policy = FileScope::default();
    let identity = Files::open("workspace", root, &[], policy.clone())
        .unwrap()
        .identity();
    let check = |reserved: &[PathBuf]| {
        Tree {
            workspace: "workspace",
            root,
            identity,
            denied: &[],
            reserved,
            scope: &policy,
        }
        .prepare("git_pull", &request, true)
    };
    assert!(check(&[remote.path().join("unrelated")]).is_ok());
    for protected in [remote.path().to_owned(), bare.clone(), bare.join("future")] {
        assert!(matches!(check(&[protected]), Err(Error::FileScope)));
    }
}

#[test]
fn push_and_fast_forward_use_an_isolated_local_bare_target() {
    let source = staged();
    let root = source.path();
    let branch = branch(root);
    let remote = tempfile::tempdir().unwrap();
    let bare = remote.path().join("remote.git");
    git(
        remote.path(),
        &["init", "--bare", "-q", bare.to_str().unwrap()],
    );
    git(root, &["remote", "add", "origin", bare.to_str().unwrap()]);
    let head = run(commit(root)).unwrap()["head"].clone();
    let request = json!({"branch":branch,"expected_head":head,"remote":"origin"});
    let result = run(sync(root, "git_push", request.clone())).unwrap();
    assert_eq!(result["head"], head);
    let sink = tempfile::tempdir().unwrap();
    let selected = sink.path();
    git(
        selected,
        &["clone", "--no-local", "-q", bare.to_str().unwrap(), "."],
    );
    assert_eq!(fs::read(selected.join("a")).unwrap(), b"first\n");
    fs::write(selected.join("a"), b"new\n").unwrap();
    git(selected, &["add", "a"]);
    git(selected, &["commit", "-qm", "update"]);
    let force = sync(
        root,
        "git_push",
        json!({"branch":branch,"expected_head":head,"remote":"origin","force":true}),
    );
    git(selected, &["push", "-q", "origin", &branch]);
    let auth = auth();
    let grant = match auth.decide(force.action()) {
        Decision::Allow(grant) => grant,
        Decision::Ask(challenge) => challenge
            .approve_once(&auth.binding, force.action().fingerprint)
            .unwrap(),
        _ => panic!("Expected a grant or a challenge"),
    };
    assert!(matches!(
        force.execute(grant, &StopToken::default(), || Ok(auth.clone())),
        Err(Error::FileConflict)
    ));
    let result = run(sync(root, "git_pull", request)).unwrap();
    assert_ne!(result["head"], head);
    assert_eq!(fs::read(root.join("a")).unwrap(), b"new\n");
    git(root, &["fsck", "--no-progress"]);
    assert_eq!(
        run(action(root, "git_status", json!({}))).unwrap()["entries"],
        json!([])
    );
}

#[test]
fn a_copy_commit_includes_approved_new_files_without_removing_excluded_tracked_files() {
    let dir = staged();
    let root = dir.path();
    fs::write(root.join(".env"), b"placeholder").unwrap();
    git(root, &["add", ".env"]);
    git(root, &["commit", "-qm", "seed"]);
    let branch = branch(root);
    let old = fs::read_to_string(root.join(".git/refs/heads").join(&branch)).unwrap();
    let identity = Files::open("workspace", root, &[], FileScope::default())
        .unwrap()
        .identity();
    let tree = Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope: &FileScope::default(),
    };
    fs::remove_file(root.join(".env")).unwrap();
    fs::write(root.join("doc"), b"new").unwrap();
    let args = json!({"expected_head":old.trim_end(),"branch":branch,"message":"selected"});
    let paths = vec!["a".into(), "doc".into()];
    let call = tree
        .commit(&args, Some(&paths), Some(1_800_000_000), Some(true))
        .unwrap();
    let proposed = call.target();
    let result = run(call).unwrap();
    assert_eq!(result["head"], proposed["prepared_commit"]);
    git(root, &["cat-file", "-e", "HEAD:.env"]);
    git(root, &["cat-file", "-e", "HEAD:doc"]);
    git(root, &["diff", "--cached", "--exit-code"]);
}

#[test]
fn a_copy_commit_preserves_staging_outside_the_approved_selection() {
    let dir = staged();
    let root = dir.path();
    git(root, &["commit", "-qm", "seed"]);
    fs::write(root.join("private"), b"user staging\n").unwrap();
    git(root, &["add", "private"]);
    fs::write(root.join("a"), b"approved\n").unwrap();
    let identity = Files::open("workspace", root, &[], FileScope::default())
        .unwrap()
        .identity();
    let tree = Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope: &FileScope::default(),
    };
    let head = fs::read_to_string(root.join(".git/refs/heads").join(branch(root))).unwrap();
    let args = json!({"expected_head":head.trim_end(),"branch":branch(root),"message":"selected"});
    run(tree
        .commit(&args, Some(&["a".into()]), Some(1_800_000_000), Some(true))
        .unwrap())
    .unwrap();
    git(root, &["ls-files", "--error-unmatch", "private"]);
    git(root, &["diff", "--exit-code", "--", "private"]);
    git(root, &["diff", "--cached", "--exit-code", "--", "a"]);
    git(
        root,
        &["diff", "--exit-code", "HEAD~1", "HEAD", "--", "private"],
    );
}

#[test]
fn a_copy_commit_cannot_discard_a_partially_staged_file() {
    let dir = staged();
    let root = dir.path();
    git(root, &["commit", "-qm", "seed"]);
    fs::write(root.join("a"), b"user staging\n").unwrap();
    git(root, &["add", "a"]);
    let index = fs::read(root.join(".git/index")).unwrap();
    fs::write(root.join("a"), b"unstaged changes\n").unwrap();
    let identity = Files::open("workspace", root, &[], FileScope::default())
        .unwrap()
        .identity();
    let tree = Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope: &FileScope::default(),
    };
    let head = fs::read_to_string(root.join(".git/refs/heads").join(branch(root))).unwrap();
    let args =
        json!({"expected_head":head.trim_end(),"branch":branch(root),"message":"overlapping"});
    assert!(matches!(
        tree.commit(&args, Some(&["a".into()]), Some(1_800_000_000), Some(true)),
        Err(Error::FileConflict)
    ));
    assert_eq!(fs::read(root.join(".git/index")).unwrap(), index);
}

#[test]
fn the_reviewed_copy_tree_cannot_be_replaced_during_approval() {
    let dir = staged();
    let root = dir.path();
    git(root, &["commit", "-qm", "seed"]);
    let branch = branch(root);
    let old = fs::read_to_string(root.join(".git/refs/heads").join(&branch)).unwrap();
    let identity = Files::open("workspace", root, &[], FileScope::default())
        .unwrap()
        .identity();
    let tree = Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope: &FileScope::default(),
    };
    fs::write(root.join("a"), b"reviewed").unwrap();
    let args = json!({"expected_head":old.trim_end(),"branch":branch,"message":"selected"});
    let call = tree.commit(&args, Some(&["a".into()]), None, None).unwrap();
    let auth = auth();
    let Decision::Ask(challenge) = auth.decide(call.action()) else {
        panic!("Model commit did not require approval")
    };
    let grant = challenge
        .approve_once(&auth.binding, call.action().fingerprint)
        .unwrap();
    fs::write(root.join("a"), b"replacement").unwrap();
    assert!(matches!(
        call.execute(grant, &StopToken::default(), || Ok(auth.clone())),
        Err(Error::FileConflict)
    ));
    assert_eq!(
        fs::read_to_string(root.join(".git/refs/heads").join(&branch)).unwrap(),
        old
    );
}

#[test]
fn detached_commits_need_a_copy_selection_and_an_explicit_head() {
    let dir = staged();
    let root = dir.path();
    git(root, &["commit", "-qm", "seed"]);
    let branch = branch(root);
    let old = fs::read_to_string(root.join(".git/refs/heads").join(&branch)).unwrap();
    fs::write(root.join(".git/HEAD"), old.as_bytes()).unwrap();
    fs::write(root.join("a"), b"changed").unwrap();
    let identity = Files::open("workspace", root, &[], FileScope::default())
        .unwrap()
        .identity();
    let tree = Tree {
        workspace: "workspace",
        root,
        identity,
        denied: &[],
        reserved: &[],
        scope: &FileScope::default(),
    };
    let args = json!({"expected_head":old.trim_end(),"branch":"HEAD","message":"selected"});
    assert!(tree.inspect("git_commit", &args, false).is_err());
    tree.inspect("git_commit", &args, true).unwrap();
    let call = tree
        .commit(&args, Some(&["a".into()]), Some(1_800_000_000), Some(true))
        .unwrap();
    let result = run(call).unwrap();
    assert_eq!(
        fs::read_to_string(root.join(".git/HEAD"))
            .unwrap()
            .trim_end(),
        result["head"]
    );
    assert_eq!(
        fs::read_to_string(root.join(".git/refs/heads").join(&branch)).unwrap(),
        old
    );
}
