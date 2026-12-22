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
        CREATE TABLE zeek_runs(id, session_id, turn_id, config_snapshot_id, snapshot_json, status);
        CREATE TABLE zeek_config_snapshots(id, snapshot_json);
        CREATE TABLE zeek_hyper_work_items(id, session_id, management_state, intent);
        CREATE TABLE zeek_hyper_retained_reads(turn_id);
        CREATE TABLE zeek_workspaces(id, location_epoch, root_identity, deleted_at);
        CREATE TABLE zeek_sessions(id PRIMARY KEY, workspace_id, deleted_at);
        CREATE TABLE zeek_messages(id, owner_session_id, turn_id, version);
        CREATE TABLE zeek_session_messages(session_id, message_id, frozen_version, context_epoch, context_visible,
             UNIQUE(session_id,message_id));
        INSERT INTO zeek_hyper_work_items VALUES('item','source','managed','work');
        INSERT INTO zeek_workspaces VALUES('workspace',1,'root',NULL);
        INSERT INTO zeek_sessions VALUES('source','workspace',NULL),('child','workspace',NULL);
        INSERT INTO zeek_messages VALUES('input','source','turn',1),('result','source','turn',3);
        INSERT INTO zeek_session_messages VALUES('source','input',NULL,1,1),('source','result',NULL,1,1),
            ('child','input',1,2,1),('child','result',2,2,1);
    ")?;
    db.execute_batch(include_str!("../../schema.sql"))?;
    let limit = json!({"mandate_id":"mandate","work_item_id":"item","source_passages_verified":true,
        "allowed_model_routes":{"provider":"bound"}});
    db.execute(
        "INSERT INTO zeek_config_snapshots VALUES('snapshot',?)",
        [json!({"execution_limit":limit}).to_string()],
    )?;
    retained(
        &db,
        "zeek_hyper_mandates",
        1,
        json!({"id":"mandate","work_item_id":"item","status":"active",
        "allowed_model_routes":limit["allowed_model_routes"]}),
    )?;
    for (i, status) in ["active", second].into_iter().enumerate() {
        let run = format!("run{i}");
        retained(
            &db,
            "zeek_hyper_assignments",
            i,
            json!({"run_id":run,"status":status,
            "run_limit_ref":"ref","work_item_id":"item","config_digest":"digest"}),
        )?;
        let snapshot = json!({"id":run,"session_id":"source","execution_limit":limit,
            "execution_limit_ref":"ref","config_digest":"digest"});
        db.execute(
            "INSERT INTO zeek_runs VALUES(?,'source','turn','snapshot',?,'succeeded')",
            params![run, snapshot.to_string()],
        )?;
    }
    Ok(db)
}

#[test]
fn repeated_managed_grants_retain_the_same_frozen_memberships() -> Result<()> {
    let db = managed_runs("active")?;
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
    let db = managed_runs("active")?;
    assert!(import_history(&db)?.is_empty());
    db.execute(
        "UPDATE zeek_history_route_fences SET source_version=3
                   WHERE session_id='child' AND message_id='result'",
        [],
    )?;
    assert_eq!(import_history(&db)?, ["unverifiable_managed_history"]);
    Ok(())
}
