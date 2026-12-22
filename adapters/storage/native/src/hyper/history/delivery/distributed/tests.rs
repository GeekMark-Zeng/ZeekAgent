//! Archived reports number the summary first, then every action, regardless
//! of how many separate user requirements requested those conclusions.
use super::*;

const STEPS: &[&str] = &["Rerun.", "Reconcile."];

fn restore(
    steps: &[&str],
    numbers: &[usize],
    quote: &str,
    kind: &str,
    peer: bool,
) -> Result<Value> {
    let db = Connection::open_in_memory()?;
    db.execute_batch(
        "CREATE TABLE zeek_hyper_workspace_reports(
        id TEXT,objective_id TEXT,work_item_id TEXT,run_id TEXT,detail_json TEXT);",
    )?;
    let source = json!({"id":"result","version":1,"digest":"sha256:source","kind":kind,"workspace_id":"w",
        "workspace_name":"Restore","task_id":"work","session_id":"s","run_id":"r","generation":1});
    let mut row = source.clone();
    row["summary"] = json!("Unverified backup. Rerun and reconcile.");
    db.execute(
        "INSERT INTO zeek_hyper_workspace_reports VALUES('result','goal','work','r',?)",
        [row.to_string()],
    )?;
    let advice = json!({"requirements":["Advise the release."],"status":"verified","summary":"Hold.",
        "next_steps":steps,"citations":[{"source":source,"quote":quote,"claim_numbers":numbers}]});
    let mut outcomes = vec![
        json!({"state":"local_verified","reply":source}),
        json!({"state":"review_required","requirement":"Advise the release."}),
    ];
    if peer {
        outcomes[0]["peer_evidence"] = json!([{"task_id":"other","run_id":"other-run"}]);
    }
    synthesis(&db, "goal", &advice, &mut outcomes)?;
    Ok(outcomes.remove(1))
}

#[test]
fn one_request_can_require_a_summary_and_two_independently_supported_steps() -> Result<()> {
    let result = restore(STEPS, &[1, 2, 3], "Rerun and reconcile.", "result", false)?;
    assert_eq!(result["state"], "coordinator_verified");
    assert_eq!(
        result["synthesis"]["citations"][0]["claim_numbers"],
        json!([1, 2, 3])
    );
    Ok(())
}

fn rollup(quote: &str) -> Result<Value> {
    let db = Connection::open_in_memory()?;
    db.execute_batch(
        "CREATE TABLE zeek_hyper_workspace_reports(
       id TEXT,objective_id TEXT,work_item_id TEXT,run_id TEXT,detail_json TEXT);",
    )?;
    let mut results = vec![];
    let mut citations = vec![];
    for k in 1..=2 {
        let id = format!("report{k}");
        let task = format!("task{k}");
        let run = format!("run{k}");
        let source = json!({"id":id,"version":1,"digest":format!("sha256:result{k}"),"kind":"result",
            "workspace_id":format!("w{k}"),"workspace_name":format!("Release{k}"),"task_id":task,
            "session_id":format!("s{k}"),"run_id":run,"generation":1});
        let mut body = source.clone();
        body["summary"] = json!("Artifacts saved. Tests passed.");
        db.execute(
            "INSERT INTO zeek_hyper_workspace_reports VALUES(?,'goal',?,?,?)",
            params![id, task, run, body.to_string()],
        )?;
        results.push(json!({"state":"local_verified","reply":source}));
        citations.push(json!({"source":source,"quote":quote,"claim_numbers":[1]}));
    }
    let request = "Finally report the workspace results.";
    results.push(json!({"state":"review_required","requirement":request}));
    let summary = concat!(
        "Formal acceptance is complete for 2 workspaces. ",
        "The versioned workspace findings and verification evidence are attached below."
    );
    let advice = json!({"requirements":[request],"status":"verified","summary":summary,"citations":citations});
    synthesis(&db, "goal", &advice, &mut results)?;
    Ok(results.pop().unwrap())
}

#[test]
fn historical_rollup_uses_complete_result_bodies() -> Result<()> {
    assert_eq!(
        rollup("Artifacts saved. Tests passed.")?["state"],
        "coordinator_verified"
    );
    Ok(())
}

#[test]
fn historical_rollup_rejects_a_single_passage_of_a_longer_result() -> Result<()> {
    assert_eq!(rollup("Tests passed.")?["state"], "review_required");
    Ok(())
}

#[test]
fn citing_the_summary_alone_does_not_prove_the_next_steps() -> Result<()> {
    let result = restore(STEPS, &[1], "Rerun and reconcile.", "result", false)?;
    assert_eq!(result["state"], "review_required");
    assert!(result.get("synthesis").is_none());
    Ok(())
}

#[test]
fn a_substring_of_a_report_is_not_the_published_passage() -> Result<()> {
    assert_eq!(
        restore(&[], &[1], "verified backup.", "result", false)?["state"],
        "review_required"
    );
    Ok(())
}

#[test]
fn progress_does_not_replace_the_signed_result() -> Result<()> {
    assert_eq!(
        restore(&[], &[1], "Unverified backup.", "progress", false)?["state"],
        "review_required"
    );
    Ok(())
}

#[test]
fn another_contributor_cannot_replace_the_participants_result() -> Result<()> {
    assert_eq!(
        restore(&[], &[1], "Unverified backup.", "result", true)?["state"],
        "review_required"
    );
    Ok(())
}
