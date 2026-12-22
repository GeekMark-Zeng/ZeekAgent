use super::*;
use sha2::{Digest, Sha256};

fn retained(db: &Connection, table: &str, ordinal: usize, source: Value) -> Result<()> {
    let text = source.to_string();
    let digest = hex::encode(Sha256::digest(text.as_bytes()));
    db.execute(
        "INSERT INTO zeek_history_rows VALUES(?,?,?,?)",
        params![table, ordinal, text, digest],
    )?;
    Ok(())
}

// Two runs issued on the same turn each carry a grant. The selected run, row
// order, or a retired assignment cannot widen the other's destination set.
fn managed_runs(second: &str) -> Result<Connection> {
    let db = Connection::open_in_memory()?;
    db.execute_batch("
        CREATE TABLE zeek_history_rows(table_name, ordinal, entity_json, digest);
        CREATE TABLE zeek_runs(id, session_id, turn_id, config_snapshot_id, snapshot_json, status, generation);
        CREATE TABLE zeek_hyper_objectives(id, intent, review_required, conversation_id);
        CREATE TABLE zeek_hyper_conversations(id,deleted_at);
        CREATE TABLE zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text);
        CREATE TABLE zeek_hyper_instructions(id,objective_id,work_item_id,input_id,session_id,run_id,message_id,
            message_version,message_digest,mandate_json);
        CREATE TABLE zeek_config_snapshots(id, snapshot_json);
        CREATE TABLE zeek_hyper_work_items(id, session_id, management_state, intent, objective_id, workspace_id,
            development_id,run_id,source_input_id,input_revision);
        CREATE TABLE zeek_hyper_retained_reads(turn_id);
        CREATE TABLE zeek_workspaces(id, location_epoch, root_identity, deleted_at);
        CREATE TABLE zeek_sessions(id PRIMARY KEY, workspace_id, deleted_at);
        CREATE TABLE zeek_messages(id, owner_session_id, turn_id, version,role,status,content_digest,source_ids);
        CREATE TABLE zeek_session_messages(session_id, message_id, frozen_version, context_epoch, context_visible,
             UNIQUE(session_id,message_id));
        INSERT INTO zeek_hyper_objectives VALUES('objective','active',0,'thread');
        INSERT INTO zeek_hyper_conversations VALUES('thread',NULL);
        INSERT INTO zeek_hyper_work_items VALUES('item','source','managed','active','objective','workspace',
            'development','run0','origin',2);
        INSERT INTO zeek_hyper_inputs VALUES('origin','objective',2,'user','Review.');
        INSERT INTO zeek_hyper_instructions VALUES('inst','objective','item','origin','source','run0','input',
            1,'md','{\"archived\":true}');
        INSERT INTO zeek_workspaces VALUES('workspace',1,'root',NULL);
        INSERT INTO zeek_sessions VALUES('source','workspace',NULL),('child','workspace',NULL);
        INSERT INTO zeek_messages VALUES('input','source','turn',1,'user','completed','md','[\"origin\"]'),
            ('result','source','turn',3,'assistant','completed','rd','[]');
        INSERT INTO zeek_session_messages VALUES('source','input',NULL,1,1),('source','result',NULL,1,1),
            ('child','input',1,2,1),('child','result',2,2,1);
    ")?;
    db.execute_batch(include_str!("../../schema.sql"))?;
    let limit = json!({"id":"ref","mandate_id":"mandate:origin","work_item_id":"item",
        "mandate_revision":1,"permission_level":"workspace_readonly","source_passages_verified":true,
        "allowed_model_routes":{"provider":"bound"}});
    retained(
        &db,
        "zeek_hyper_inputs",
        0,
        json!({"id":"origin","objective_id":"objective","issuer_kind":"user",
        "text":"Review.","content_digest":digest(&json!("Review."))?,"input_revision":2,
        "control_epoch":1,"request_epoch":"epoch","delivery_state":"proposed","work_item_id":null}),
    )?;
    db.execute(
        "INSERT INTO zeek_config_snapshots VALUES('snapshot',?)",
        [json!({"execution_limit":limit,"workspace_id":"workspace","development_id":"development"}).to_string()],
    )?;
    retained(
        &db,
        "zeek_hyper_mandates",
        1,
        json!({"id":"mandate:origin","work_item_id":null,"status":"active","issuer_ref":"origin",
        "revocation_epoch":1,"version":1,"scope_refs":"[\"origin\"]","objective_id":"objective",
        "allowed_model_routes":limit["allowed_model_routes"]}),
    )?;
    for (i, status) in ["active", second].into_iter().enumerate() {
        if status.is_empty() {
            continue;
        }
        let run = format!("run{i}");
        retained(
            &db,
            "zeek_hyper_assignments",
            i,
            json!({"run_id":run,"status":status,"generation":1,"mandate_revision":1,"input_revision":2,
            "run_limit_ref":"ref","work_item_id":"item","config_digest":"digest"}),
        )?;
        let snapshot = json!({"id":run,"session_id":"source","execution_limit":limit,"generation":1,
            "turn_id":"turn","development_id":"development",
            "execution_limit_ref":"ref","config_digest":"digest"});
        db.execute(
            "INSERT INTO zeek_runs VALUES(?,'source','turn','snapshot',?,'succeeded',1)",
            params![run, snapshot.to_string()],
        )?;
    }
    Ok(db)
}

#[test]
fn repeated_managed_grants_retain_the_same_frozen_memberships() -> Result<()> {
    let db = managed_runs("")?;
    assert_eq!(import_history(&db)?, Vec::<String>::new());
    assert_eq!(import_history(&db)?, Vec::<String>::new());
    let rows: i64 = db.query_row(
        "SELECT count(*) FROM zeek_history_route_fences
        WHERE json_extract(destinations,'$.provider')='bound'",
        [],
        |row| row.get(0),
    )?;
    assert_eq!(rows, 4);
    let frozen: i64 = db.query_row(
        "SELECT source_version FROM zeek_history_route_fences
        WHERE session_id='child' AND message_id='result' AND context_epoch=2",
        [],
        |row| row.get(0),
    )?;
    assert_eq!(frozen, 2);
    Ok(())
}

#[test]
fn revoked_second_grant_closes_every_route_including_forks() -> Result<()> {
    let db = managed_runs("revoked")?;
    assert!(import_history(&db)?.is_empty());
    let denied: i64 = db.query_row(
        "SELECT count(*) FROM zeek_history_route_fences WHERE destinations='{}'",
        [],
        |row| row.get(0),
    )?;
    assert_eq!(denied, 4);
    Ok(())
}

#[test]
fn unknown_managed_source_cannot_be_treated_as_a_duplicate() -> Result<()> {
    let db = managed_runs("active")?;
    db.execute("UPDATE zeek_runs SET turn_id='missing' WHERE id='run1'", [])?;
    assert_eq!(import_history(&db)?, ["unverifiable_managed_history"]);
    Ok(())
}

#[test]
fn a_collision_with_a_different_frozen_version_remains_blocked() -> Result<()> {
    let db = managed_runs("")?;
    assert!(import_history(&db)?.is_empty());
    db.execute(
        "UPDATE zeek_history_route_fences SET source_version=3
                   WHERE session_id='child' AND message_id='result'",
        [],
    )?;
    assert_eq!(import_history(&db)?, ["unverifiable_managed_history"]);
    Ok(())
}

fn only_empty_destinations(db: &Connection) -> Result<()> {
    assert!(import_history(db)?.is_empty());
    let allowed: i64 = db.query_row(
        "SELECT count(*) FROM zeek_history_route_fences WHERE destinations<>'{}'",
        [],
        |r| r.get(0),
    )?;
    assert_eq!(allowed, 0);
    Ok(())
}

#[test]
fn another_goals_instruction_does_not_authorize_the_same_workspace() -> Result<()> {
    let db = managed_runs("")?;
    db.execute("UPDATE zeek_hyper_inputs SET objective_id='unrelated'", [])?;
    only_empty_destinations(&db)
}

#[test]
fn a_missing_source_receipt_is_not_recovered_from_a_matching_title() -> Result<()> {
    let db = managed_runs("")?;
    db.execute(
        "UPDATE zeek_messages SET source_ids='[]' WHERE id='input'",
        [],
    )?;
    only_empty_destinations(&db)
}

#[test]
fn an_unrelated_recipient_cannot_borrow_an_objective_wide_grant() -> Result<()> {
    let db = managed_runs("")?;
    db.execute(
        "UPDATE zeek_hyper_instructions SET work_item_id='different'",
        [],
    )?;
    only_empty_destinations(&db)
}

#[test]
fn superseded_assignment_does_not_inherit_a_sibling_grant() -> Result<()> {
    let db = managed_runs("superseded")?;
    db.execute("UPDATE zeek_hyper_work_items SET run_id='run1'", [])?;
    only_empty_destinations(&db)
}

#[test]
fn overlapping_instructions_without_a_common_route_block_the_export() -> Result<()> {
    let db = managed_runs("")?;
    retained(
        &db,
        "zeek_hyper_inputs",
        1,
        json!({"id":"second","objective_id":"objective","issuer_kind":"user",
        "text":"Another input.","content_digest":digest(&json!("Another input."))?,"input_revision":1,
        "control_epoch":1,"request_epoch":"epoch","delivery_state":"proposed","work_item_id":null}),
    )?;
    retained(
        &db,
        "zeek_hyper_mandates",
        2,
        json!({"id":"mandate:second","work_item_id":null,
        "status":"active","issuer_ref":"second","revocation_epoch":1,"version":1,
        "scope_refs":["second"],"objective_id":"objective","allowed_model_routes":{"provider":"different"}}),
    )?;
    only_empty_destinations(&db)
}

#[test]
fn a_source_review_gate_applies_to_the_original_and_fork_until_reviewed() -> Result<()> {
    let db = managed_runs("")?;
    assert!(import_history(&db)?.is_empty());
    db.execute("UPDATE zeek_hyper_objectives SET review_required=1", [])?;
    for (owner, epoch) in [("source", 1), ("child", 2)] {
        assert_eq!(current_sources(&db, owner, epoch).unwrap_err().status, 403);
    }
    db.execute("UPDATE zeek_hyper_objectives SET review_required=0", [])?;
    current_sources(&db, "child", 2)?;
    db.execute("UPDATE zeek_hyper_work_items SET intent='stopped'", [])?;
    assert_eq!(current_sources(&db, "child", 2).unwrap_err().status, 403);
    Ok(())
}

fn delivered(goal: &str, owner: &str, route: &str) -> Result<Connection> {
    let db = managed_runs("")?;
    retained(
        &db,
        "zeek_hyper_inputs",
        1,
        json!({
            "id":"command","objective_id":"objective","issuer_kind":"coordinator",
            "parent_input_id":"origin","input_revision":2,"mandate_revision":1,
            "control_epoch":1,"request_epoch":"epoch","delivery_state":"delivered","work_item_id":"item"
        }),
    )?;
    retained(
        &db,
        "zeek_hyper_mandates",
        2,
        json!({
            "id":"mandate:command","work_item_id":"item","status":"active","issuer_ref":"origin",
            "revocation_epoch":1,"version":1,"scope_refs":["origin",owner],"objective_id":"objective",
            "allowed_model_routes":{"provider":route}
        }),
    )?;
    retained(
        &db,
        "zeek_hyper_transitions",
        0,
        json!({
            "id":"delivery","scope_kind":"work_item","scope_id":"item","action":"deliver_input",
            "status":"delivered","objective_id":goal,"cause_ref":"command","database_epoch":"epoch"
        }),
    )?;
    Ok(db)
}

#[test]
fn directed_delivery_must_cite_the_same_objective() -> Result<()> {
    only_empty_destinations(&delivered("other", "item", "bound")?)
}

#[test]
fn directed_delivery_must_cite_the_actual_recipient() -> Result<()> {
    only_empty_destinations(&delivered("objective", "other", "bound")?)
}

#[test]
fn directed_delivery_narrows_but_cannot_replace_the_original_route() -> Result<()> {
    let db = delivered("objective", "item", "bound")?;
    assert!(import_history(&db)?.is_empty());
    let allowed: usize = db.query_row(
        "SELECT count(*) FROM zeek_history_route_fences WHERE json_extract(destinations,'$.provider')='bound'",
        [], |r|r.get(0)
    )?;
    assert_eq!(allowed, 4);
    only_empty_destinations(&delivered("objective", "item", "unrelated")?)
}

#[test]
fn a_reassigned_turn_cannot_carry_the_old_destinations() -> Result<()> {
    let db = managed_runs("")?;
    db.execute("UPDATE zeek_runs SET turn_id='other'", [])?;
    db.execute(
        "UPDATE zeek_messages SET turn_id='other' WHERE id='result'",
        [],
    )?;
    assert_eq!(import_history(&db)?, ["unverifiable_managed_history"]);
    let count: i64 = db.query_row(
        "SELECT count(*) FROM zeek_history_route_fences WHERE destinations='{}'",
        [],
        |r| r.get(0),
    )?;
    assert_eq!(count, 4);
    Ok(())
}
