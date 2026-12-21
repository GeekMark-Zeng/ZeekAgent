use super::Entry;
use serde_json::json;

pub const COORDINATION: &[&str] = &[
    "start_agent_task",
    "get_agent_tasks",
    "wait_agent_tasks",
    "reply_agent_task",
    "cancel_agent_task",
    "send_agent_task_message",
];

pub(super) fn catalog() -> Vec<Entry> {
    let id = json!({"type":"string","minLength":1,"maxLength":256});
    let revision = json!({"type":"integer","minimum":1});
    let cursor = json!({"type":"integer","minimum":0});
    let task = json!({"type":"string","minLength":1,"maxLength":32768});
    let note = json!({"type":"string","maxLength":32768});
    let criterion = json!({"type":"string","minLength":1,"maxLength":4096});
    let checks = json!({"type":"array","items":criterion,"minItems":1,"maxItems":64});
    let exclusions = json!({"type":"array","items":criterion,"maxItems":64});
    let paths = json!({"type":"array","items":criterion,"uniqueItems":true,"maxItems":256});
    let contract = json!({
        "title":{"type":"string","minLength":1,"maxLength":160},
        "purpose":{"type":"string","enum":["analysis","implementation","verification"]},
        "task":task,
        "context":note,
        "template_ref":{"type":["string","null"],"minLength":1,"maxLength":512},
        "requested_capabilities":{"type":["array","null"],"uniqueItems":true,"maxItems":6,"items":{
            "type":"string","enum":["file_read","file_edit","validation","web_read","artifact_read","skill_read"]}},
        "read_paths":{"type":["array","null"],"maxItems":256,"uniqueItems":true,"items":{
            "type":"object","required":["kind","path"],"additionalProperties":false,"properties":{
                "kind":{"type":"string","enum":["file","subtree"]},"path":criterion}}},
        "role_brief":{"type":"string","maxLength":4096},
        "writable_paths":paths,
        "acceptance_criteria":checks,"non_goals":exclusions,
        "owner_key":{"type":["string","null"],"pattern":"^[a-zA-Z0-9_-]{1,64}$"},
        "depends_on":{"type":"array","maxItems":64,"items":id,"uniqueItems":true},
        "input_artifact_ids":{"type":"array","maxItems":4096,"items":id,"uniqueItems":true},
        "images":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,
            "required":["type","artifact_id"],"properties":{"type":{"const":"image"},
            "artifact_id":id,"detail":{"enum":["auto","low","high"]}}}}
    });
    vec![
        Entry::new(
            "start_agent_task",
            "Start a bounded child task. Include every writable file in explicit read_paths. Empty read_paths excludes project files.",
            contract,
            &["title", "purpose", "task", "acceptance_criteria"],
        ),
        Entry::new(
            "get_agent_tasks",
            "Inspect task results and revisions. Use task_ids for full details.",
            json!({"task_ids":{"type":"array","maxItems":64,"items":id},"after_cursor":cursor,
                "include_completed":{"type":"boolean"},"limit":{"type":"integer","minimum":1,"maximum":64}}),
            &[],
        ),
        Entry::new(
            "wait_agent_tasks",
            "Wait for actionable child updates after the supplied cursor.",
            json!({"after_cursor":cursor,"timeout_seconds":{"type":"number","minimum":0,"maximum":30}}),
            &[],
        ),
        Entry::new(
            "reply_agent_task",
            "Review the exact revision. Resume only with a focused message.",
            json!({"task_id":id,"expected_revision":revision,
               "action":{"type":"string","enum":["accept","resume","takeover","retire"]},
               "contract_update":{"type":["object","null"],"required":["task","acceptance_criteria","non_goals"],
                   "properties":{"task":task,"acceptance_criteria":checks,"non_goals":exclusions},
                   "additionalProperties":false},"message":note,"writable_paths":paths}),
            &["task_id", "expected_revision", "action"],
        ),
        Entry::new(
            "cancel_agent_task",
            "Cancel one task and settle any active operations.",
            json!({"task_id":id,"expected_revision":revision}),
            &["task_id", "expected_revision"],
        ),
        Entry::new(
            "send_agent_task_message",
            "Send information without changing the task's authority.",
            json!({"task_id":id,"expected_revision":revision,"content":task,
                "kind":{"type":"string","enum":["context","guidance","clarification"]}}),
            &["task_id", "expected_revision", "content"],
        ),
        Entry::new(
            "report_agent_blocked",
            "Describe a missing fact or conflicting assigned requirements.",
            json!({"message":{"type":"string","minLength":1,"maxLength":8192},
                "missing_fact":{"type":["string","null"],"minLength":3,"maxLength":1024},
                "reason":{"type":"string","enum":["missing_fact","contract_conflict"]},
                "conflicting_requirements":{"type":"array","maxItems":8,
                        "items":{"type":"string","minLength":8,"maxLength":2048}}}),
            &["message"],
        ),
    ]
}
