//! Exercise the formal decision and the actual repair admission separately.
//! A record made before a settings change cannot authorize a later write.
use super::*;

async fn editable(check: impl AsyncFnOnce(&Trial) -> Result<()>) {
    with_workspace(false, "standard", "workspace_full", check).await
}

async fn live(trial: &Trial, policy: Value) -> Result<()> {
    trial
        .apply(move |db, _, _| {
            db.execute(
                "UPDATE zeek_settings SET body=json_patch(body,json(?))",
                [json!({"pipeline":{"verification":policy}}).to_string()],
            )?;
            Ok(())
        })
        .await
}

async fn failed(trial: &Trial) -> Result<Decision> {
    let frozen = trial.frozen(&trial.parent).await?;
    let proposed = json!({
        "status":"failed","summary":"The example omits prior review.",
        "findings":["The guide omits the required review record."],
        "dependency_paths":[SOURCE],"affected_paths":[SOURCE],"process_ids":[],
        "acceptance_items":[{"requirement":QUESTION,"status":"failed","evidence":"Missing review record.",
            "dependency_paths":[SOURCE],"process_ids":[],"failure_origin":"product"}]
    });
    let result = frozen.evaluate(&trial.store, proposed)?;
    assert_eq!(
        result.assessment().status,
        zeekagent_verification::Status::Failed
    );
    trial
        .apply(move |db, req, lease| verification::record(db, req, lease, &result))
        .await
}

async fn admit(trial: &Trial) -> Result<bool> {
    let parent = trial.parent.clone();
    trial
        .apply(move |db, req, lease| verification::admit_repair(db, req, lease, &parent))
        .await
}

#[tokio::test]
async fn zero_live_repairs_prevent_a_product_repair_decision() {
    editable(async |trial| {
        live(trial, json!({"max_repairs":0})).await?;
        let decision = failed(trial).await?;
        assert_eq!(decision.next, Next::Preserve);
        assert!(!decision.consumes_repair && decision.read_only);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn admission_rechecks_the_live_limit_even_after_a_repair_was_proposed() {
    editable(async |trial| {
        assert_eq!(failed(trial).await?.next, Next::RepairProduct);
        live(trial, json!({"max_repairs":0})).await?;
        assert!(!admit(trial).await?);
        trial
            .apply(|db, _, _| {
                assert!(
                    !db.prepare_cached("SELECT 1 FROM zeek_verification_admissions")?
                        .exists([])?
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn an_exhausted_legacy_development_cannot_obtain_a_new_allowance() {
    editable(async|trial| {
        trial.apply(|db,_,lease|{
            db.execute("UPDATE zeek_developments SET snapshot_json=json_set(snapshot_json,
                '$.automatic_repair_limit',1,'$.automatic_repair_receipts',json_array('final:previous:1:0'))
                WHERE id=?",[lease.configuration["development_id"].as_str()])?;
            Ok(())
        }).await?;
        assert_eq!(failed(trial).await?.next,Next::Preserve);
        Ok(())
    }).await
}

#[tokio::test]
async fn an_existing_module_repair_counts_against_the_shared_limit() {
    editable(async |trial| {
        live(trial, json!({"max_repairs":1})).await?;
        trial
            .apply(|db, _, lease| {
                db.execute(
                    "UPDATE zeek_developments SET snapshot_json=json_set(snapshot_json,
                '$.module_pipeline',json_object('repair_limit',1,
                     'repair_batches',json_array(json_object('id','module-repair'))))
                WHERE id=?",
                    [lease.configuration["development_id"].as_str()],
                )?;
                Ok(())
            })
            .await?;
        assert_eq!(failed(trial).await?.next, Next::Preserve);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn disabled_auto_does_not_grant_a_write_or_an_automatic_pass() {
    editable(async |trial| {
        live(trial, json!({"automatic":false})).await?;
        let policy = trial.apply(verification::required_for_run).await?;
        assert!(!policy.automatic);
        assert_eq!(failed(trial).await?.next, Next::Preserve);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn one_repair_is_reserved_once_across_recovery() {
    editable(async |trial| {
        live(trial, json!({"max_repairs":1})).await?;
        assert_eq!(failed(trial).await?.next, Next::RepairProduct);
        assert!(admit(trial).await?);
        assert!(!admit(trial).await?);
        trial
            .apply(|db, _, _| {
                assert_eq!(
                    db.query_row(
                        "SELECT count(*) FROM zeek_verification_admissions
                WHERE action='repair_product'",
                        [],
                        |row| row.get::<_, i64>(0)
                    )?,
                    1
                );
                Ok(())
            })
            .await
    })
    .await
}

#[tokio::test]
async fn a_legacy_journal_and_its_matching_module_batch_are_one_repair() {
    editable(async |trial| {
        trial
            .apply(|db, _, lease| {
                db.execute(
                    "UPDATE zeek_developments SET snapshot_json=json_set(snapshot_json,
                '$.automatic_repair_limit',2,'$.automatic_repair_receipts',json_array('module:old'),
                '$.module_pipeline',json_object('repair_limit',2,
                     'repair_batches',json_array(json_object('id','old'))))
                WHERE id=?",
                    [lease.configuration["development_id"].as_str()],
                )?;
                Ok(())
            })
            .await?;
        assert_eq!(failed(trial).await?.next, Next::RepairProduct);
        assert!(admit(trial).await?);
        assert!(!admit(trial).await?);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn the_default_global_ceiling_does_not_increase_the_standard_repair_count() {
    editable(async |trial| {
        let policy = trial.apply(verification::required_for_run).await?;
        assert_eq!(policy.max_repairs, 2);
        Ok(())
    })
    .await
}
