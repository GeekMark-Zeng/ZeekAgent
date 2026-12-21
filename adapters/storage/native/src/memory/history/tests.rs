use super::*;
use crate::Store;

fn add(db: &Connection, table: &str, row: Value) -> Result<()> {
    let body = row.to_string();
    let hash = digest(&row)?;
    db.execute(
        "INSERT INTO zeek_history_rows(table_name,ordinal,entity_json,digest)
        SELECT ?1,coalesce(max(ordinal),0)+1,?2,?3 FROM zeek_history_rows WHERE table_name=?1",
        params![table, body, &hash[7..]],
    )?;
    Ok(())
}

async fn restore(mismatch: bool, missing: bool) -> Result<Vec<String>> {
    let temp = tempfile::tempdir().unwrap();
    let store = Store::open(temp.path().join("native")).await?;
    let result=store.write(move|db|{
        let stamp="2026-11-05T12:33:44Z";
        db.execute("INSERT INTO zeek_history_transfer(id,manifest_digest,manifest_json,stage,created_at)
            VALUES(1,?,'{}','loading',?)", params!["0".repeat(64),stamp])?;
        add(db,"zeek_service_meta",json!({"key":"user_id","value_json":json!("test-owner").to_string()}))?;
        add(db,"zeek_memory_catalog",json!({"id":"mem","version":3,"scope":"user","scope_id":"test-owner","deleted":0}))?;
        let data=json!({"id":"mem","version":3,"created_at":stamp,"updated_at":stamp,"content":"Check release dates.",
            "scope":"user","scope_id":if mismatch{"other"}else{"test-owner"},"source_ids":[],"source_digest":null,
            "retain_forever":true,"confidence":1.0,"status":"active","category":"decision"});
        if !missing{
            add(db,"store",json!({"prefix":"users.test-owner.memories","key":"mem",
                "value":{"$bytes":STANDARD.encode(serde_json::to_vec(&data)?)}}))?;
        }
        let issues=import_history(db)?;
        if issues.is_empty(){
            let result=super::super::relevant(db,None,"release",3)?;
            assert_eq!(result.len(),1);
            assert_eq!(result[0]["scope_id"],"test-owner");
            assert_eq!(result[0]["version"],3);
            assert_eq!(result[0]["never_forget"],true);
            assert!(result[0].get("retain_forever").is_none());
        }
        Ok(issues)
    }).await;
    store.shutdown().await?;
    result
}

#[tokio::test]
async fn legacy_fact_requires_its_original_catalog_namespace_version_and_identity() {
    assert!(restore(false, false).await.unwrap().is_empty());
    assert_eq!(restore(true, false).await.unwrap_err().status, 409);
}

#[tokio::test]
async fn a_missing_authoritative_value_blocks_activation_without_falling_back_to_an_index() {
    assert_eq!(
        restore(false, true).await.unwrap(),
        ["missing_authoritative_memory"]
    );
}
