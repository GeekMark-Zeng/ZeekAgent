use super::Entry;
use serde_json::json;

pub const GIT_READS: &[&str] = &["git_status", "git_diff", "git_log"];
pub const GIT_PROPOSALS: &[&str] = &["git_commit", "git_pull", "git_push"];

pub(super) fn catalog() -> Vec<Entry> {
    let path = json!({"type":"string","minLength":1,"maxLength":4096});
    let oid = json!({"type":"string","pattern":"^(?:[a-f0-9]{40}|[a-f0-9]{64})$"});
    let branch = json!({"type":"string","minLength":1,"maxLength":255});
    let remote = json!({"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"});
    let sync = json!({"branch":branch,"remote":remote,"expected_head":oid});
    let mut push = sync.clone();
    push["force"] = json!({"type":"boolean"});
    vec![
        Entry::new(
            "git_status",
            "List status entries and the current branch and HEAD. Paths are workspace-relative.",
            json!({"path":path,"limit":{"type":"integer","minimum":1,"maximum":1000}}),
            &[],
        ),
        Entry::new(
            "git_diff",
            "Show the bounded diff for a workspace path. The default comparison is HEAD.",
            json!({"path":path,"comparison":{"enum":["head","unstaged","staged"]},
                "context_lines":{"type":"integer","minimum":0,"maximum":20}}),
            &[],
        ),
        Entry::new(
            "git_log",
            "Read recent commits. Use expected_head to pin continued pages.",
            json!({"path":path,"limit":{"type":"integer","minimum":1,"maximum":100},
                "skip":{"type":"integer","minimum":0,"maximum":10000},"expected_head":oid}),
            &[],
        ),
        Entry::new(
            "git_commit",
            "Propose a commit of eligible working-copy files. Each change requires user review.",
            json!({"branch":branch,"expected_head":{"anyOf":[oid,{"const":"unborn"}]},
                "message":{"type":"string","minLength":1,"maxLength":8192}}),
            &["branch", "expected_head", "message"],
        ),
        Entry::new(
            "git_pull",
            "Propose a reviewed fast-forward of a clean branch at its observed remote HEAD.",
            sync,
            &["branch", "expected_head", "remote"],
        ),
        Entry::new(
            "git_push",
            "Propose pushing this exact HEAD to an approved remote. Force requires an exact lease.",
            push,
            &["branch", "expected_head", "remote"],
        ),
    ]
}
