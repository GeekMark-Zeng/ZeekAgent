use super::*;

async fn stage(store: &Store, owner: &Arc<Lease>, actor: &str) -> Result<String> {
    let req = call(store, "stage");
    let current = owner.clone();
    let user = actor.to_owned();
    store.write(move|db|{
        let proposal=ProposedAction{workspace_id:current.workspace_id.clone().unwrap(),
            tool:"delete_directory".into(),effect:Effect::FileDelete,targets:Targets::AllInside,
            high_risk:true,fingerprint:[91;32]};
        let admitted=effects::admit(db,&req,&current,Dispatch{
            public_call:None,
            key:"delete/test",invocation:&user,proposal:&proposal,arguments:json!({"path":"tmp"}),
            target:json!({"workspace_id":current.workspace_id,"path":"tmp",
                "tree_digest":format!("sha256:{}","0".repeat(64)),"entries":1}),
            context:json!({"mode":"trusted_local","working_copy_id":current.working_copy_id}),
            permission_revision:execution::permission_revision(db,&current.session_id)?,
            read_only:false,reusable:false,
        })?;
        let Admission::Granted(permit)=admitted else{return Err(invalid())};
        let operation=id(&permit.operation)?.to_string();
        permit.grant.consume(&effects::authority(db,&req,&current,&operation)?,&proposal).unwrap();
        Ok(operation)
    }).await
}

async fn ambiguous(
    host: &crate::review::tests::Host,
    owner: Arc<Lease>,
    actor: &str,
) -> Result<(Value, Value)> {
    let op = stage(&host.store, &owner, actor).await?;
    let note = artifacts::prepare_output(
        &host.store,
        Owner::Run(&owner),
        &op,
        "note.txt",
        "text/plain",
        b"An operator note, not a native directory receipt.",
        256,
    )?;
    let req = call(&host.store, "crash");
    host.store
        .write(move |db| {
            let artifact = artifacts::attach(
                db,
                &req,
                Owner::Run(&owner),
                &note,
                json!({"purpose":"evidence"}),
            )?;
            let op = effects::settle(
                db,
                &req,
                Owner::Run(&owner),
                &op,
                effects::Outcome::Unknown,
                Value::Null,
            )?;
            Ok((op, artifact))
        })
        .await
}

#[tokio::test]
async fn an_interrupted_tree_preserves_only_authorized_observations_and_stays_unsettled() {
    let project = tempfile::tempdir().unwrap();
    let dir = project.path().join("tmp");
    std::fs::create_dir(&dir).unwrap();
    for revoked in [false, true] {
        let file = dir.join("part.txt");
        std::fs::write(&file, b"old").unwrap();
        fixture::run(
            Some(project.path()),
            "workspace_full",
            async |host, owner, actor| {
                let op = stage(&host.store, &owner, actor).await?;
                let stop = Cancellation::new();
                host.capture(
                    owner.clone(),
                    inputs::Stage::Before(op.clone()),
                    None,
                    false,
                    &stop,
                )
                .await?;
                std::fs::remove_file(&file).unwrap();
                if revoked {
                    let key = op.clone();
                    host.store
                        .write(move |db| {
                            assert_eq!(
                                db.execute(
                                    "DELETE FROM zeek_effect_permits WHERE operation_id=?",
                                    [key]
                                )?,
                                1
                            );
                            Ok(())
                        })
                        .await?;
                }
                let result = host
                    .interrupted_tree(owner.clone(), op.clone(), &stop)
                    .await;
                assert!(matches!(result, ResultKind::Unknown));
                let req = call(&host.store, "settleInterrupted");
                let record = host
                    .store
                    .write(move |db| {
                        effects::settle(
                            db,
                            &req,
                            Owner::Run(&owner),
                            &op,
                            effects::Outcome::Unknown,
                            Value::Null,
                        )?;
                        execution::recorded_changes(db, &owner.run_id)
                    })
                    .await?;
                assert_eq!(record["unknown_operations"], 1);
                assert_eq!(record["total"], if revoked { 0 } else { 1 });
                if !revoked {
                    assert_eq!(record["files"][0]["kind"], "delete");
                    assert_eq!(record["files"][0]["path"], "tmp/part.txt");
                }
                Ok(())
            },
        )
        .await;
    }
}

async fn resolve(
    host: &crate::review::tests::Host,
    op: &Value,
    note: &Value,
    outcome: &str,
) -> Result<Value> {
    let mut req = call(&host.store, "resolveOperation");
    req.path.insert("operation_id".into(), id(op)?.into());
    req.version = op["version"].as_i64();
    req.body = json!({"action_digest":op["action_digest"],"expected_version":req.version,"outcome":outcome,
        "result":if outcome=="confirmed_succeeded"{json!({"artifact_id":note["id"],"digest":note["digest"]})}else{Value::Null},
        "evidence_artifact_ids":[note["id"]]});
    let dir = host.store.directory().to_owned();
    let req = host
        .store
        .read(move |db| {
            effects::prepare_resolution(db, &mut req, &dir)?;
            Ok(req)
        })
        .await?;
    host.store
        .write(move |db| Ok(effects::handle(db, &req)?.body))
        .await
}

#[tokio::test]
async fn an_operator_note_cannot_replace_the_missing_directory_result() {
    crate::review::tests::workspace("workspace_full", false, async |host, owner, actor| {
        let (op, art) = ambiguous(host, owner, actor).await?;
        let rejected = resolve(host, &op, &art, "confirmed_succeeded").await;
        assert!(rejected.is_err(), "{rejected:?}");
        assert_eq!(resolve(host, &op, &art, "abort").await?["status"], "failed");
        Ok(())
    })
    .await
}

#[tokio::test]
async fn interrupted_destructive_actions_cannot_be_reset_for_an_automatic_retry() {
    crate::review::tests::workspace("workspace_full", false, async |host, owner, actor| {
        let (op, art) = ambiguous(host, owner, actor).await?;
        let rejected = resolve(host, &op, &art, "confirmed_not_executed").await;
        assert!(rejected.is_err(), "{rejected:?}");
        Ok(())
    })
    .await
}
