//! Project through the real native schema, with inert synthetic snapshots and
//! no file or model access. All fixtures are discarded at transaction rollback.
use super::*;
use sha2::{Digest, Sha256};

fn fixture() -> Result<Connection> {
    let db = Connection::open_in_memory()?;
    crate::store::initialize(&db, true, vec![])?;
    db.execute_batch(r#"
       BEGIN;
       PRAGMA defer_foreign_keys=ON;
       INSERT INTO zeek_workspaces(id,version,created_at,updated_at,canonical_root,display_name,display_name_key,
           vcs_kind,root_identity) VALUES('w',1,'t','t','C:/Release','Review','review','none','{"device":1,"inode":7}');
       INSERT INTO zeek_history_identities VALUES('w','{"device":4294967297,"inode":7}','available',
           '{"device":1,"inode":7}');
       INSERT INTO zeek_sessions(id,version,created_at,updated_at,workspace_id,title,permission_level,execution_mode,
           working_copy_id) VALUES('s',1,'t','t','w','Review','workspace_readonly','trusted_local','copy');
       INSERT INTO zeek_working_copies(id,version,created_at,updated_at,workspace_id,session_id,job_id,status,snapshot_json)
           VALUES('copy',1,'t','t','w','s','job','ready','{}');
       INSERT INTO zeek_runs(id,version,created_at,updated_at,session_id,turn_id,thread_id,config_snapshot_id,generation,
           status,snapshot_json) VALUES('r',1,'t','t','s','turn','thread','config',1,'succeeded',
             '{"id":"r","development_id":"dev","session_id":"s","generation":1}');
       INSERT INTO zeek_developments VALUES('dev','s','completed',1,'{"created_at":"t"}');
       INSERT INTO zeek_development_executions VALUES('r','dev',1,'settled');
       INSERT INTO zeek_invocations VALUES('actor',1,'t','t','r','parent',1,'key',1,'succeeded',
           '{"id":"actor","task_id":"child","kind":"subagent","status":"succeeded","generation":1,"run_id":"r"}');
    "#).expect("insert isolated historical rows");
    Ok(db)
}
fn retain(db: &Connection, table: &str, item: Value) -> Result<()> {
    let raw = item.to_string();
    db.execute(
        "INSERT INTO zeek_history_rows(table_name,ordinal,entity_json,digest)
        VALUES(?,1,?,?)",
        params![table, raw, hex::encode(Sha256::digest(&raw))],
    )?;
    Ok(())
}

#[test]
fn archived_task_limits_do_not_gain_the_live_workspace_selector() -> Result<()> {
    let db = fixture()?;
    let prior = json!({
        "scope_id":"dev","revision":2,"sequence":1,"processed":1,
        "inputs":[{"kind":"turn","id":"m1","run_id":"r"}],
        "restrictions":[{"id":2,"source_ids":["m1"],"evidence":"Only in this workspace.",
            "write_scope":{"allow":[{"kind":"subtree","path":".","operations":["write"]}],"deny":[]}}]
    });
    retain(
        &db,
        "zeek_task_constraints",
        json!({
            "session_id":"s","scope_id":"dev","snapshot_json":prior.to_string()
        }),
    )?;
    assert_eq!(import_history(&db)?, ["task_scope_requires_review"]);
    Ok(())
}
fn verification(db: &Connection, status: &str, path: &str) -> Result<()> {
    let child = json!({"id":"child","revision":1,"run_id":"r","development_id":"dev","logical_key":"task",
        "generation":1,"status":status,"invocation_id":"actor","execution_epoch":1,
        "contract":{"title":"Review","purpose":"verification","task":"Check release notes.",
         "acceptance_criteria":["Signed"],"read_paths":[{"kind":"file","path":path},
         {"kind":"file","path":"README.md"}]}});
    retain(
        db,
        "zeek_agent_tasks",
        json!({"id":"child","revision":1,"run_id":"r","development_id":"dev",
        "logical_key":"task","snapshot_json":child.to_string()}),
    )?;
    retain(
        db,
        "zeek_agent_task_leases",
        json!({"task_id":"child","owner":null}),
    )?;
    Ok(())
}
fn listing(db: &Connection) -> Result<Value> {
    let mut req = Call::new("listAgentTasks");
    req.path
        .insert("development_id".to_owned(), "dev".to_owned());
    Ok(super::super::handle(db, &req)?.body)
}

#[test]
fn historical_verification_inputs_are_readable_without_becoming_permissions() -> Result<()> {
    let db = fixture()?;
    verification(&db, "succeeded", ".zeek/agent.yaml")?;
    assert!(import_history(&db)?.is_empty());
    let listed = listing(&db)?;
    let contract = &listed["items"][0]["contract"];
    assert_eq!(contract["read_paths"][0]["path"], ".zeek/agent.yaml");
    assert!(
        serde_json::from_value::<TaskContract>(contract.clone())?
            .validate()
            .is_err()
    );
    assert!(super::super::get(&db, "child").is_err());
    assert!(
        db.prepare(
            "SELECT 1 FROM zeek_delegations WHERE id='child' AND mandate_json IS NULL
        AND lease_token IS NULL AND parent_id IS NULL"
        )?
        .exists([])?
    );
    Ok(())
}
#[test]
fn an_outstanding_development_cannot_use_archived_verification_inputs() -> Result<()> {
    let db = fixture()?;
    verification(&db, "succeeded", ".zeek/agent.yaml")?;
    db.execute("UPDATE zeek_developments SET status='paused'", [])?;
    assert_eq!(import_history(&db)?, ["delegated_task_requires_review"]);
    assert!(listing(&db).is_err());
    Ok(())
}
#[test]
fn archived_verifications_cannot_represent_a_traversal_as_a_historical_file() -> Result<()> {
    let db = fixture()?;
    verification(&db, "succeeded", ".zeek/../secret.yaml")?;
    assert_eq!(import_history(&db)?, ["delegated_task_requires_review"]);
    assert!(listing(&db).is_err());
    Ok(())
}
fn write(db: &Connection, op: &str, path: &str) -> Result<()> {
    let hash = format!("sha256:{}", hex::encode(Sha256::digest(b"text")));
    let snap = format!("snapshot-{op}");
    let stored = json!({"id":op,"run_id":"r","generation":1,"status":"succeeded",
       "target":{"workspace_id":"w","path":path,"root_path":"C:/Release"},
       "execution_context":{"working_copy_id":"copy"},
       "normalized_action":{"tool":"write_file","arguments":{"path":path},"after_snapshot_id":snap,
          "changes":[{"path":path,"after_hash":hash}]},
       "result":{"operation_id":op,"path":path,"after_snapshot_id":snap,"digest":hash}});
    db.execute("INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,logical_key,run_id,generation,
          status,snapshot_json) VALUES(?1,1,'t','t','run:r',?1,'r',1,'succeeded',?2)",params![op,stored.to_string()])?;
    db.execute(
        "INSERT INTO zeek_snapshots VALUES(?,'w','t',?)",
        params![snap, json!({"manifest":{"digest":snap}}).to_string()],
    )?;
    db.execute(
        "INSERT INTO zeek_history_snapshot_files VALUES(?,?,?,4,0)",
        params![snap, path, hash],
    )?;
    Ok(())
}
fn reserve(db: &Connection) -> Result<()> {
    db.execute("UPDATE zeek_developments SET status='paused'", [])?;
    retain(
        db,
        "zeek_development_file_reservations",
        json!({"development_id":"dev","version":2,"executor":"main",
        "root_key":if cfg!(windows){"c:\\release:4294967297:7"}else{"C:/Release:4294967297:7"},
        "path_key":"docs/readme.md"}),
    )
}
fn blocked(db: &Connection) -> Result<()> {
    assert_eq!(
        import_history(db)?,
        ["pending_write_reservation_requires_review"]
    );
    assert!(!db.prepare("SELECT 1 FROM zeek_write_owners")?.exists([])?);
    Ok(())
}
#[test]
#[cfg(windows)]
fn original_windows_case_key_keeps_its_exact_snapshot_write_lease() -> Result<()> {
    let db = fixture()?;
    reserve(&db)?;
    write(&db, "first", "docs/README.md")?;
    assert!(import_history(&db)?.is_empty());
    assert!(
        db.prepare(
            "SELECT 1 FROM zeek_write_owners WHERE workspace_id='w' AND path_key='docs/readme.md'
        AND development_id='dev' AND operation_id='first'"
        )?
        .exists([])?
    );
    db.execute(
        "UPDATE zeek_developments SET status='cancelled' WHERE id='dev'",
        [],
    )?;
    assert!(!db.prepare("SELECT 1 FROM zeek_write_owners")?.exists([])?);
    Ok(())
}
#[test]
#[cfg(windows)]
fn case_distinct_recorded_writes_must_not_compete_for_one_reservation() -> Result<()> {
    let db = fixture()?;
    reserve(&db)?;
    write(&db, "first", "docs/readme.md")?;
    write(&db, "second", "docs/README.md")?;
    blocked(&db)
}
#[test]
fn a_content_mismatch_prevents_reservation_transfer() -> Result<()> {
    let db = fixture()?;
    reserve(&db)?;
    write(&db, "write", "docs/readme.md")?;
    db.execute("UPDATE zeek_history_snapshot_files SET hash='changed'", [])?;
    blocked(&db)
}
#[test]
fn a_changed_root_cannot_claim_a_paused_write() -> Result<()> {
    let db = fixture()?;
    reserve(&db)?;
    write(&db, "write", "docs/readme.md")?;
    db.execute("UPDATE zeek_workspaces SET root_identity='{}'", [])?;
    blocked(&db)
}
#[test]
fn a_different_working_copy_cannot_inherit_an_identically_named_file() -> Result<()> {
    let db = fixture()?;
    reserve(&db)?;
    write(&db, "write", "docs/readme.md")?;
    db.execute(
        "UPDATE zeek_operations SET snapshot_json=json_set(snapshot_json,
        '$.execution_context.working_copy_id','another')",
        [],
    )?;
    blocked(&db)
}
