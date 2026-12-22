//! Replanning a user instruction can supersede its original quotation bounds.
use super::*;
use sha2::{Digest, Sha256};

fn database() -> Result<Connection> {
    let db = Connection::open_in_memory()?;
    db.execute_batch(crate::hyper::SCHEMA)?;
    db.execute_batch("CREATE TABLE zeek_history_rows(ordinal INTEGER PRIMARY KEY,table_name,entity_json,digest);
        INSERT INTO zeek_hyper_conversations(id,title,created_at,updated_at) VALUES('c','Review','t','t');
        INSERT INTO zeek_hyper_objectives(id,conversation_id,version,title,created_at,updated_at,intent,closure,
            control_epoch,context_epoch,input_revision,requirements_revision,review_required)
            VALUES('g','c',2,'Review','t','t','active','open',1,1,2,3,0);
        INSERT INTO zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text,request_json,created_at,delivery_json)
            VALUES('i','g',1,'user','Read. Check.','{}','t','{}'),('j','g',2,'user','Verify.','{}','t','{}');")?;
    Ok(db)
}
fn previous(source: &str, version: i64, stop: i64) -> Result<Value> {
    let db = database()?;
    let add = |table: &str, row: Value| -> Result<()> {
        let raw = row.to_string();
        db.execute(
            "INSERT INTO zeek_history_rows(table_name,entity_json,digest) VALUES(?,?,?)",
            params![table, raw, hex::encode(Sha256::digest(&raw))],
        )?;
        Ok(())
    };
    for (start, end) in [(0, 5), (6, 12)] {
        add(
            "zeek_hyper_source_spans",
            json!({"objective_id":"g","source_input_id":"i",
            "source_revision":1,"plan_revision":2,"start_offset":start,"end_offset":end,
            "participant_indices":[],"joint_required":0}),
        )?;
    }
    let row = json!({"source":source,"start":0,"end":stop,"generation":1,"message_id":"m","run_id":"r",
        "process_ids":[],"proof_digest":"superseded"});
    add(
        "zeek_hyper_notifications",
        json!({"objective_id":"g","id":"old",
        "purpose":"final","status":"published","updated_at":"t",
        "source_refs":{"input_revision":version,"requirements_revision":version+1,"outcomes":[row]}}),
    )?;
    restore(&db, &mut BTreeSet::new())?;
    let raw: String = db.query_row(
        "SELECT results_json FROM zeek_hyper_deliveries WHERE id='old'",
        [],
        |r| r.get(0),
    )?;
    Ok(serde_json::from_str::<Value>(&raw)?[0].clone())
}

#[test]
fn a_superseded_delivery_preserves_its_original_text_without_revalidating_it() {
    let item = previous("i", 1, 12).unwrap();
    assert_eq!(item["requirement"], "Read. Check.");
    assert_eq!(item["state"], "evidence_stale");
    assert!(item.get("reply").is_none());
}
#[test]
fn a_current_delivery_cannot_invent_an_unregistered_span() {
    assert!(previous("i", 2, 12).is_err());
}
#[test]
fn a_superseded_delivery_cannot_exceed_the_original_message() {
    assert!(previous("i", 1, 13).is_err());
}
#[test]
fn a_superseded_delivery_cannot_read_an_unrelated_message() {
    assert!(previous("foreign", 1, 12).is_err());
}

fn unplanned(positions: Value) -> Result<(String, Option<String>)> {
    let db = database()?;
    let row=json!({"objective_id":"g","source_input_id":"i","source_revision":1,"plan_revision":null,
    "start_offset":0,"end_offset":5,"owner_index":null,"participant_indices":positions,"joint_required":0}).to_string();
    db.execute(
        "INSERT INTO zeek_history_rows(table_name,entity_json,digest)
        VALUES('zeek_hyper_source_spans',?,?)",
        params![row, hex::encode(Sha256::digest(&row))],
    )?;
    restore(&db, &mut BTreeSet::new())?;
    Ok(db.query_row(
        "SELECT state,owner_task_id FROM zeek_hyper_requirements",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?)
}

#[test]
fn unplanned_input_survives_without_work_authority() {
    assert_eq!(
        unplanned(json!([])).unwrap(),
        ("unassigned".to_string(), None)
    );
}
#[test]
fn unplanned_input_cannot_infer_a_plan_from_participants() {
    assert!(unplanned(json!([0])).is_err());
}

#[test]
fn successive_historical_updates_of_one_subject_remain_individually_readable() -> Result<()> {
    let db = database()?;
    for n in 1..=2 {
        let raw=json!({"id":format!("notice{n}"),"objective_id":"g","subject_id":"g","purpose":"execution_summary",
            "semantic_revision":1,"read_revision":n-1,"updated_at":"t","status":"published",
            "source_refs":{"results":[{"task_id":"work","status":if n==1{"incomplete"}else{"completed"}}]}}).to_string();
        db.execute(
            "INSERT INTO zeek_history_rows(table_name,entity_json,digest)
            VALUES('zeek_hyper_notifications',?,?)",
            params![raw, hex::encode(Sha256::digest(&raw))],
        )?;
    }
    super::super::notices::restore(&db)?;
    let total: (i64, i64) = db.query_row(
        "SELECT count(*),sum(read_revision) FROM zeek_hyper_notifications
        WHERE subject_id='g' AND purpose='execution_summary'",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    assert_eq!(total, (2, 1));
    Ok(())
}
