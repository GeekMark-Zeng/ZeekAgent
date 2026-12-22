use super::*;
use sha2::{Digest, Sha256};

fn imported(epoch: Option<Value>) -> Result<Value> {
    let db = Connection::open_in_memory()?;
    db.execute_batch(crate::hyper::SCHEMA)?;
    db.execute_batch(
        "CREATE TABLE zeek_history_rows(ordinal INTEGER PRIMARY KEY,table_name,entity_json,digest);
        CREATE TABLE zeek_workspaces(id TEXT PRIMARY KEY,location_epoch INTEGER);
        CREATE TABLE zeek_sessions(id TEXT PRIMARY KEY);
        INSERT INTO zeek_workspaces VALUES('w',9);
        INSERT INTO zeek_hyper_conversations(id,title,created_at,updated_at) VALUES('c','Review','t','t');
        INSERT INTO zeek_hyper_objectives(id,conversation_id,version,title,created_at,updated_at,intent,closure,
            control_epoch,context_epoch,input_revision,requirements_revision,review_required)
            VALUES('g','c',1,'Review','t','t','active','open',1,1,1,1,1);
        INSERT INTO zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text,request_json,created_at,delivery_json)
            VALUES('i','g',1,'user','Verify','{}','t','{\"deliveries\":[]}');"
    )?;
    let mut workspace = json!({"id":"w","version":1,"name":"Release","root_path":"C:/release"});
    if let Some(value) = epoch {
        workspace["location_epoch"] = value;
    }
    let target = json!({"id":"target","work_item_id":"t","objective_id":"g","source_input_id":"i",
        "input_revision":1,"proposal_index":0,"outcome":"Check","workspace":workspace.to_string()});
    let task = json!({"id":"t","objective_id":"g","workspace_id":"w","settings_revision":1,
        "management_state":"managed","intent":"active","priority":0,"created_at":"t","version":1});
    for (table, item) in [
        ("zeek_hyper_target_resolutions", target),
        ("zeek_hyper_work_items", task),
    ] {
        let bytes = item.to_string();
        db.execute(
            "INSERT INTO zeek_history_rows(table_name,entity_json,digest) VALUES(?,?,?)",
            params![table, bytes, hex::encode(Sha256::digest(&bytes))],
        )?;
    }
    restore_items(&db, &mut BTreeSet::new())?;
    let raw: String = db.query_row(
        "SELECT detail_json FROM zeek_hyper_work_items WHERE id='t'",
        [],
        |r| r.get(0),
    )?;
    Ok(serde_json::from_str::<Value>(&raw)?["location_epoch"].clone())
}

#[test]
fn omitted_location_means_the_first_binding_never_the_latest() -> Result<()> {
    assert_eq!(imported(None)?, 1);
    Ok(())
}

#[test]
fn a_supplied_location_survives_the_projection() -> Result<()> {
    assert_eq!(imported(Some(json!(3)))?, 3);
    Ok(())
}

#[test]
fn explicit_null_cannot_infer_the_first_location() {
    assert!(imported(Some(Value::Null)).is_err());
}

#[test]
fn non_positive_location_is_not_a_binding() {
    for value in [json!(0), json!(-1)] {
        assert!(imported(Some(value)).is_err())
    }
}
