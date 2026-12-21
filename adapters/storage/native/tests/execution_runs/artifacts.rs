use super::*;
use zeekagent_storage::{
    artifacts,
    effects::{self, Owner, Plan},
};

async fn operation(svc: &Fixture<'_>, lease: &Lease) -> Result<String> {
    let grant = lease.clone();
    svc.write(move |db,req|{
        let record=effects::register(db,req,Owner::Run(&grant),Plan{
            key:"trusted-capture",invocation:None,action:json!({"tool":"capture"}),
            target:json!({"type":"output"}),context:json!({"mode":"trusted_local"}),permission_epoch:0
        })?;
        let id=record["id"].as_str().unwrap();
        db.execute(
            "UPDATE zeek_operations SET version=2,status='running',claim_token=?1,
               snapshot_json=json_set(snapshot_json,'$.status','running','$.version',2) WHERE id=?2",
            [&grant.token,id]
        )?;
        Ok(id.to_owned())
    }).await
}

#[tokio::test]
async fn artifact_source_requires_the_original_worker_and_visible_session() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        svc.start("Other", None, false).await?;
        let lease = svc.lease().await?;
        let other = svc.lease().await?;
        let id = operation(svc, &lease).await?;
        let output = artifacts::prepare_output(
            svc.store,
            Owner::Run(&lease),
            &id,
            "../report.txt",
            "text/plain",
            b"OK",
            2,
        )?;
        let attached = svc
            .write(move |db, req| {
                let attach = |l: &Lease, origin: Value| {
                    artifacts::attach(db, req, Owner::Run(l), &output, origin)
                };
                assert!(attach(&other, json!({})).is_err());
                assert!(attach(&lease, json!({"session_id":other.session_id})).is_err());
                assert!(attach(&lease, json!({"kind":"upload"})).is_err());
                let saved = attach(&lease, json!({"file_stage":"after"}))?;
                assert_eq!(attach(&lease, json!({"file_stage":"after"}))?, saved);
                assert_eq!(saved["filename"], "report.txt");
                assert_eq!(saved["origin"]["operation_id"], id);
                assert_eq!(saved["origin"]["run_id"], lease.run_id);
                assert_eq!(saved["origin"]["session_id"], lease.session_id);
                assert_eq!(saved["byte_length"], 2);
                Ok(saved["id"].as_str().unwrap().to_owned())
            })
            .await?;
        assert_eq!(
            artifacts::download(svc.store, attached.clone()).await?.1,
            b"OK"
        );
        svc.write(|db, _| {
            db.execute(
                "UPDATE zeek_sessions SET deleted_at='2026-12-21T00:00:00Z'",
                [],
            )?;
            Ok(())
        })
        .await?;
        assert_eq!(
            artifacts::download(svc.store, attached)
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_fresh_output_cannot_be_pinned_to_a_previously_settled_operation() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        let id = operation(svc, &lease).await?;
        let owned = lease.clone();
        let operation = id.clone();
        svc.write(move |db, req| {
            effects::settle(
                db,
                req,
                Owner::Run(&owned),
                &operation,
                effects::Outcome::Succeeded,
                json!({"done":true}),
            )?;
            Ok(())
        })
        .await?;
        let output = artifacts::prepare_output(
            svc.store,
            Owner::Run(&lease),
            &id,
            "late",
            "text/plain",
            b"other",
            16,
        )?;
        svc.write(move |db, req| {
            assert_eq!(
                artifacts::attach(db, req, Owner::Run(&lease), &output, json!({}))
                    .unwrap_err()
                    .status,
                409
            );
            Ok(())
        })
        .await
    })
    .await
}

#[tokio::test]
async fn working_copy_and_upload_byte_limits_remain_distinct() {
    setup(async |svc| {
        svc.start("First", None, false).await?;
        let lease = svc.lease().await?;
        let id = operation(svc, &lease).await?;
        let bytes = vec![b'x'; artifacts::UPLOAD_LIMIT + 1];
        let status = artifacts::upload(
            svc.store,
            json!({"filename":"large"}),
            "big",
            bytes,
            "text/plain".into(),
        )
        .await
        .unwrap_err()
        .status;
        assert_eq!(status, 413);
        let output = artifacts::prepare_output(
            svc.store,
            Owner::Run(&lease),
            &id,
            "out",
            "text/plain",
            b"too much",
            2,
        );
        assert_eq!(output.err().unwrap().status, 413);
        Ok(())
    })
    .await
}
