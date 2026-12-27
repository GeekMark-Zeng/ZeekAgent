use super::copies::{activate, begin_op, point};
use super::*;
use zeekagent_storage::{
    effects::{self, Owner},
    execution::{AttemptSpec, InvocationSpec, Phase, PhaseState},
};

async fn change(
    svc: &Fixture<'_>,
    lease: &Lease,
    key: &str,
    before: &[u8],
    after: &[u8],
) -> Result<()> {
    let id = begin_op(svc, lease, key).await?;
    point(svc, lease, &id, false, before).await?;
    point(svc, lease, &id, true, after).await?;
    let lease = lease.clone();
    svc.write(move |db, req| {
        let result = effects::settle(
            db,
            req,
            Owner::Run(&lease),
            &id,
            effects::Outcome::Succeeded,
            json!({"code":0}),
        )?;
        execution::notify_changes(db, req, &result)
    })
    .await
}

async fn query(
    svc: &Fixture<'_>,
    lease: &Lease,
    op: &str,
    pairs: &[(&str, &str)],
) -> Result<Value> {
    let mut req = svc.command(op);
    match op {
        "getSessionFileChanges" | "listCheckpoints" | "getCheckpointDetails" => {
            req.path
                .insert("session_id".into(), lease.session_id.clone());
        }
        _ => {
            req.path.insert("run_id".into(), lease.run_id.clone());
        }
    }
    if op == "getRunChangeDiff" {
        req.query.insert("path".into(), "note.txt".into());
    }
    for (k, v) in pairs {
        if *k == "checkpoint_id" && op == "getCheckpointDetails" {
            req.path.insert(k.to_string(), v.to_string());
        } else {
            req.query.insert(k.to_string(), v.to_string());
        }
    }
    if execution::CHANGE_READS.contains(&op) {
        Ok(execution::read_changes(svc.store, req).await?.body)
    } else {
        svc.store
            .read(move |db| Ok(execution::handle(db, &req)?.body))
            .await
    }
}

async fn diff(svc: &Fixture<'_>, lease: &Lease, params: &[(&str, &str)]) -> Result<Value> {
    query(svc, lease, "getRunChangeDiff", params).await
}

#[tokio::test]
async fn the_session_shows_the_same_partial_changes_as_the_interrupted_run() {
    for outcome in [effects::Outcome::Failed, effects::Outcome::Unknown] {
        setup(async |svc| {
            let lease = activate(svc).await?;
            let id = begin_op(svc, &lease, "interrupted").await?;
            point(svc, &lease, &id, false, b"original\n").await?;
            point(svc, &lease, &id, true, b"partial\n").await?;
            let own = lease.clone();
            svc.write(move |db, req| {
                effects::settle(db, req, Owner::Run(&own), &id, outcome, Value::Null)?;
                Ok(())
            })
            .await?;
            let run = query(svc, &lease, "getRunChanges", &[]).await?;
            let latest = query(svc, &lease, "getSessionFileChanges", &[]).await?;
            assert_eq!(run["files"][0]["path"], "note.txt");
            assert_eq!(latest, run, "{}", outcome.status());
            Ok(())
        })
        .await;
    }
}

#[tokio::test]
async fn partial_run_change_is_immutable_and_only_notifies_once() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        assert!(
            query(svc, &lease, "getSessionFileChanges", &[])
                .await?
                .is_null()
        );
        change(svc, &lease, "op", b"one\n", b"two\nthree\n").await?;
        std::fs::write(svc.projects.join("project").join("note.txt"), b"outside\n").unwrap();
        let list = query(svc, &lease, "getSessionFileChanges", &[]).await?;
        assert_eq!(list["status"], "running");
        assert_eq!(list["files"][0]["path"], "note.txt");
        assert_eq!(list["files"][0]["added_lines"], 2);
        assert_eq!(list["files"][0]["deleted_lines"], 1);
        let rerun = query(svc, &lease, "getRunChanges", &[]).await?;
        assert_eq!(list, rerun);
        let item = diff(
            svc,
            &lease,
            &[("revision", list["revision"].as_str().unwrap())],
        )
        .await?;
        assert!(
            item["diff"]
                .as_str()
                .unwrap()
                .contains("-one\n+two\n+three\n")
        );
        let total = svc
            .store
            .read(|db| {
                Ok(db.query_row(
                    "SELECT count(*) FROM zeek_events WHERE type='files.changed'",
                    [],
                    |r| r.get::<_, i64>(0),
                )?)
            })
            .await?;
        assert_eq!(total, 1);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn opening_an_unchanged_diff_reuses_the_view_but_a_new_revision_cannot_return_old_content() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        change(svc, &lease, "first", b"initial\n", b"current\n").await?;
        let initial = diff(svc, &lease, &[("view", "diff")]).await?;
        let original = &initial["page"]["document_id"];
        let next = diff(svc, &lease, &[("view", "full")]).await?;
        assert_eq!(next["page"]["document_id"], *original);
        change(svc, &lease, "second", b"current\n", b"updated\n").await?;
        let updated = diff(svc, &lease, &[("view", "full")]).await?;
        assert_ne!(updated["page"]["document_id"], *original);
        assert_eq!(updated["page"]["rows"][1]["content"], "updated");
        let earlier = diff(
            svc,
            &lease,
            &[
                ("view", "full"),
                ("document_id", original.as_str().unwrap()),
            ],
        )
        .await?;
        assert_eq!(earlier["page"]["rows"][1]["content"], "current");
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn large_projection_repeated_crossing_matches_choose_the_exact_longest_alignment() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        // A sparse five-line core has a longest common subsequence of
        // length 4 (B A C D). A single left-to-right greedy scan gets 3.
        let left = format!("{}A\nB\nA\nC\nD\nold\n", "removed\n".repeat(20001));
        let right = "B\nA\nC\nA\nD\nnew\n";
        change(svc, &lease, "sparse", left.as_bytes(), right.as_bytes()).await?;
        let result = diff(svc, &lease, &[("view", "full")]).await?;
        assert_eq!(result["page"]["total_rows"], 20009);
        let token = result["page"]["document_id"].as_str().unwrap();
        let page = diff(
            svc,
            &lease,
            &[
                ("view", "full"),
                ("document_id", token),
                ("offset", "20001"),
            ],
        )
        .await?;
        let rows = page["page"]["rows"].as_array().unwrap();
        let preserved = rows
            .iter()
            .filter(|row| row["kind"] == "normal")
            .map(|row| row["content"].as_str().unwrap())
            .collect::<String>();
        assert_eq!(preserved, "BACD");
        let summary = query(svc, &lease, "getRunChanges", &[]).await?;
        assert_eq!(summary["files"][0]["deleted_lines"], 20003);
        assert_eq!(summary["files"][0]["added_lines"], 2);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn large_projection_pages_eighty_thousand_disjoint_lines_without_a_timeout() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let body = |version: &str| {
            (0..40_000)
                .map(|index| format!("{index:06} | {version}\n"))
                .collect::<String>()
        };
        change(
            svc,
            &lease,
            "large",
            body("before").as_bytes(),
            body("after").as_bytes(),
        )
        .await?;
        let result = diff(svc, &lease, &[("view", "diff")]).await?;
        let page = &result["page"];
        assert_eq!(page["comparison_status"], "ready");
        assert_eq!(page["total_rows"], 80_000);
        assert_eq!(
            page["change_spans"],
            json!([[0, 40000, 40000, 40000, 40000]])
        );
        let token = page["document_id"].as_str().unwrap();
        for (offset, kind, number, expected) in [
            ("0", "removed", 1, "000000 | before"),
            ("39999", "removed", 40000, "039999 | before"),
            ("40000", "added", 1, "000000 | after"),
            ("79999", "added", 40000, "039999 | after"),
        ] {
            let next = diff(
                svc,
                &lease,
                &[("view", "diff"), ("document_id", token), ("offset", offset)],
            )
            .await?;
            let row = &next["page"]["rows"][0];
            assert_eq!(row["number"], number);
            assert_eq!(row["kind"], kind);
            assert_eq!(row["content"], expected);
        }
        let list = query(svc, &lease, "getRunChanges", &[]).await?;
        assert_eq!(list["files"][0]["added_lines"], 40000);
        assert_eq!(list["files"][0]["deleted_lines"], 40000);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn large_projection_keeps_ordered_ranges_and_original_line_coordinates_over_isolated_edits() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let common = (1..=30_000)
            .map(|i| format!("row {i}\n"))
            .collect::<String>();
        let old = format!("old\n{common}end");
        let new = format!("new alpha\nnew beta\n{common}final\n");
        change(svc, &lease, "edges", old.as_bytes(), new.as_bytes()).await?;
        let first = diff(svc, &lease, &[("view", "full")]).await?;
        let page = &first["page"];
        assert_eq!(
            page["change_spans"],
            json!([[0, 1, 2, 1, 2], [30003, 1, 1, 1, 1]])
        );
        let token = page["document_id"].as_str().unwrap();
        let last = diff(
            svc,
            &lease,
            &[
                ("view", "full"),
                ("document_id", token),
                ("offset", "30002"),
            ],
        )
        .await?;
        let rows = &last["page"]["rows"];
        assert_eq!(rows[0]["number"], 30002);
        assert_eq!(rows[1]["number"], 30002);
        assert_eq!(rows[1]["no_newline"], true);
        assert_eq!(rows[2]["number"], 30003);
        assert_eq!(rows[2]["no_newline"], false);
        Ok(())
    })
    .await;
}
#[tokio::test]
async fn large_projection_preserves_the_ambiguity_cap_and_each_unmodified_input() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let shared = "identical\n".repeat(20_000);
        let old = format!("first\n{shared}old");
        let new = format!("other\n{shared}new");
        change(svc, &lease, "bounded", old.as_bytes(), new.as_bytes()).await?;
        let result = diff(svc, &lease, &[("view", "diff")]).await?;
        let page = &result["page"];
        assert_eq!(page["comparison_status"], "unavailable");
        let id = page["document_id"].as_str().unwrap();
        for (view, expected) in [("before", "old"), ("after", "new")] {
            let answer = diff(
                svc,
                &lease,
                &[("view", view), ("document_id", id), ("offset", "20001")],
            )
            .await?;
            assert_eq!(answer["page"]["rows"][0]["content"], expected);
        }
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn a_paused_run_can_continue_but_the_catalog_cannot_offer_a_second_replay() {
    setup(async |svc| {
        svc.start("Pause and continue", None, false).await?;
        let lease = svc.lease().await?;
        let cp = svc.checkpoint(&lease, "model").await?;
        let paused = svc
            .apply(
                &lease,
                Action::Pause {
                    reason: "Review".into(),
                },
            )
            .await?;
        let page = query(svc, &lease, "listCheckpoints", &[]).await?;
        let item = &page["items"][0];
        assert_eq!(item["checkpoint_ref"], cp["reference"]);
        assert_eq!(item["recoverable"], false);
        assert!(item["reason"].as_str().unwrap().contains("paused"));
        svc.post(svc.command_for(&paused, "cancelRun", json!({})), "stop")
            .await?;
        let page = query(svc, &lease, "listCheckpoints", &[]).await?;
        assert_eq!(page["items"][0]["recoverable"], true);
        assert!(page["items"][0]["reason"].is_null());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn frozen_checkpoint_paths_and_diff_never_follow_a_later_revision() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        svc.checkpoint(&lease, "context").await?;
        change(svc, &lease, "first", b"old\n", b"saved\n").await?;
        let cp = svc.checkpoint(&lease, "review").await?;
        let cid = cp["reference"]["checkpoint_id"].as_str().unwrap();
        let history = query(svc, &lease, "listCheckpoints", &[("limit", "1")]).await?;
        let latest = &history["items"][0];
        assert_eq!(latest["checkpoint_ref"], cp["reference"]);
        assert_eq!(latest["task_excerpt"], "project");
        assert_eq!(latest["position"], "verification");
        assert_eq!(latest["protected_by"], json!([lease.run_id]));
        assert_eq!(latest["changed_path_count"], 1);
        assert!(!latest.to_string().contains("generated_text"));
        change(svc, &lease, "later", b"saved\n", b"later\n").await?;
        svc.checkpoint(&lease, "complete").await?;
        let cursor = history["next_cursor"].as_str().unwrap();
        let next = query(svc, &lease, "listCheckpoints", &[("cursor", cursor)]).await?;
        assert_eq!(next["items"][0]["position"], "context");
        let detail = query(
            svc,
            &lease,
            "getCheckpointDetails",
            &[
                ("checkpoint_id", cid),
                ("run_id", &lease.run_id),
                ("section", "paths"),
            ],
        )
        .await?;
        assert_eq!(detail["total"], 1);
        assert_eq!(detail["paths"], json!(["note.txt"]));
        let saved = diff(svc, &lease, &[("checkpoint_id", cid)]).await?;
        assert!(saved["diff"].as_str().unwrap().contains("+saved\n"));
        assert!(
            diff(svc, &lease, &[]).await?["diff"]
                .as_str()
                .unwrap()
                .contains("+later\n")
        );
        assert_eq!(
            diff(
                svc,
                &lease,
                &[("checkpoint_id", cid), ("delivery_message_id", "wrong")]
            )
            .await
            .unwrap_err()
            .status,
            422
        );
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn diff_pages_align_segments_and_are_bound_to_source_and_session() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let edge = "same\n".repeat(150);
        let old = format!("{edge}{}{edge}", "old\n".repeat(80));
        let new = format!("{edge}{}{edge}", "new\n".repeat(70));
        change(svc, &lease, "patch", old.as_bytes(), new.as_bytes()).await?;
        let preview = diff(svc, &lease, &[("view", "diff")]).await?;
        let page = &preview["page"];
        assert_eq!(page["change_spans"], json!([[4, 80, 70, 80, 70]]));
        assert_eq!(page["rows"].as_array().unwrap().len(), 64);
        let token = page["document_id"].as_str().unwrap();
        let counterpart = diff(
            svc,
            &lease,
            &[("view", "diff"), ("document_id", token), ("offset", "84")],
        )
        .await?;
        assert_eq!(counterpart["page"]["rows"][0]["content"], "new");
        let full = diff(svc, &lease, &[("view", "full"), ("document_id", token)]).await?;
        assert_eq!(full["page"]["change_spans"], json!([[150, 80, 70, 80, 70]]));
        assert_eq!(
            diff(
                svc,
                &lease,
                &[
                    ("view", "before"),
                    ("document_id", token),
                    ("path", "other")
                ]
            )
            .await
            .unwrap_err()
            .status,
            409
        );
        svc.write(|db, _| {
            db.execute("UPDATE zeek_sessions SET deleted_at='retired'", [])?;
            Ok(())
        })
        .await?;
        assert_eq!(
            diff(svc, &lease, &[("view", "before"), ("document_id", token)])
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn recorded_pages_split_long_unicode_lines_without_losing_the_last_character() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let lines = (0..140).map(|_| "\n").collect::<String>();
        let long = format!("{}final", "\u{1f37c}".repeat(6201));
        let new = format!("{lines}{long}");
        change(svc, &lease, "patch", b"", new.as_bytes()).await?;
        let first = diff(svc, &lease, &[("view", "after")]).await?;
        let key = first["page"]["document_id"].as_str().unwrap();
        let result = diff(
            svc,
            &lease,
            &[("view", "after"), ("document_id", key), ("offset", "139")],
        )
        .await?;
        let rows = result["page"]["rows"].as_array().unwrap();
        assert_eq!(rows[0]["number"], 140);
        assert_eq!(rows[0]["content"], "");
        assert_eq!(rows[1]["number"], 141);
        assert_eq!(rows[2]["continuation"], true);
        assert_eq!(
            rows[1..]
                .iter()
                .map(|r| r["content"].as_str().unwrap())
                .collect::<String>(),
            long
        );
        assert_eq!(rows.last().unwrap()["no_newline"], true);
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn an_unattributed_midstream_write_is_never_attributed_to_the_agent() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        change(svc, &lease, "one", b"first", b"second").await?;
        let tag = query(svc, &lease, "getRunChanges", &[]).await?["revision"]
            .as_str()
            .unwrap()
            .to_owned();
        change(svc, &lease, "two", b"different", b"final").await?;
        assert_eq!(
            query(svc, &lease, "getRunChanges", &[("revision", &tag)])
                .await
                .unwrap_err()
                .status,
            409
        );
        let changes = query(svc, &lease, "getRunChanges", &[]).await?;
        assert_eq!(changes["files"][0]["continuous"], false);
        let preview = diff(svc, &lease, &[]).await?;
        assert_eq!(preview["omitted_reason"], "intervening_changes");
        assert_eq!(preview["diff"], "");
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn a_discontinuous_historical_delivery_needs_matching_settled_endpoints() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        change(svc, &lease, "one", b"original\n", b"first\nsecond\n").await?;
        let mut file = query(svc, &lease, "getRunChanges", &[]).await?["files"][0].take();
        file["continuous"] = json!(false);
        file["line_stats_unavailable"] = json!("intervening_changes");
        for key in ["added_lines", "deleted_lines", "before_artifact_id", "after_artifact_id"] {
            file.as_object_mut().unwrap().remove(key);
        }
        let id = lease.run_id.clone();
        svc.write(move |db,_| {
            let phase = json!({"phase":"response","status":"completed","iteration":1,"generation":1,
                "details":{"delivery":{"final_message_id":"archived","files":[file]}}});
            db.execute("UPDATE zeek_runs SET snapshot_json=json_set(snapshot_json,'$.phases',json(?)) WHERE id=?",
                [json!([phase]).to_string(),id])?;
            Ok(())
        }).await?;
        let options = &[("delivery_message_id", "archived")];
        let matched = diff(svc, &lease, options).await?;
        assert_eq!(matched["added_lines"], 2, "{matched}");
        assert_eq!(matched["deleted_lines"], 1);
        change(svc, &lease, "two", b"first\nsecond\n", b"different\n").await?;
        let stale = diff(svc, &lease, options).await?;
        assert_eq!(stale["omitted_reason"], "intervening_changes");
        assert_eq!(stale["diff"], "");
        Ok(())
    }).await
}

#[tokio::test]
async fn a_delivery_keeps_its_exact_message_and_files_across_later_writes() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        change(svc, &lease, "one", b"before", b"delivered").await?;
        let own = lease.clone();
        let id = svc
            .write(move |db, req| {
                let i = execution::begin_invocation(
                    db,
                    req,
                    &own,
                    &InvocationSpec::main("main", "fixture/model"),
                )?
                .snapshot;
                let a = execution::begin_attempt(
                    db,
                    req,
                    &own,
                    &AttemptSpec::model(i["id"].as_str().unwrap(), "send", "fixture/model"),
                )?
                .snapshot;
                let id = a["id"].as_str().unwrap();
                let m = execution::complete_assistant(db, req, &own, id, "Result", "", &[])?;
                execution::finish_attempt(db, req, &own, id, "succeeded", None, None)?;
                execution::apply(
                    db,
                    req,
                    &own,
                    Action::Phase {
                        phase: Phase::Response,
                        iteration: 1,
                        status: PhaseState::Completed,
                        details: json!({"delivery":{"final_message_id":m["id"]}}),
                        reason: None,
                    },
                )?;
                Ok(m["id"].as_str().unwrap().to_owned())
            })
            .await?;
        change(svc, &lease, "two", b"delivered", b"later").await?;
        let saved = diff(svc, &lease, &[("delivery_message_id", &id)]).await?;
        assert!(saved["diff"].as_str().unwrap().contains("+delivered"));
        assert!(!saved["diff"].as_str().unwrap().contains("+later"));
        assert_eq!(
            diff(svc, &lease, &[("delivery_message_id", "other")])
                .await
                .unwrap_err()
                .status,
            404
        );
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn only_a_complete_unbound_refusal_can_retire_a_proposed_file_change() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        svc.write(move |db, req| {
            let owner = execution::begin_invocation(
                db, req, &lease, &InvocationSpec::main("main", "fixture/model"),
            )?;
            let actor = owner.snapshot["id"].as_str().unwrap();
            let op = effects::register(db, req, Owner::Run(&lease), effects::Plan {
                key: "write",
                invocation: Some(actor),
                action: json!({"tool":"write_file","adapter":"write_file","arguments":{"path":"note.txt"},
                    "scope_digest":effects::digest(&json!({}))?,"request_digest":effects::digest(&json!("test"))?}),
                target: json!({"workspace_id":lease.workspace_id,"path":"note.txt"}),
                context: json!({"working_copy_id":lease.working_copy_id,"mode":"trusted_local"}),
                permission_epoch: 1,
            })?;
            let id = op["id"].as_str().unwrap();
            let changes = || execution::recorded_changes(db, &lease.run_id);
            let attempt = execution::begin_attempt(
                db, req, &lease, &AttemptSpec::tool(actor, "write").for_call("request", "write"),
            )?;
            let attempt = attempt.snapshot["id"].as_str().unwrap();
            execution::finish_attempt(db, req, &lease, attempt, "failed", None,
                Some(json!({"code":"tool_failed"})))?;
            assert_eq!(changes()?["active_operations"], 1);
            execution::publish_message(db, req, &lease, attempt, "tool", vec![json!({
                "type":"tool_result","tool_call_id":"request","tool_name":"write",
                "data":{"tool":"write_file","failed":true,"status":"error","operation_id":null}
            })])?;
            assert_eq!(changes()?["active_operations"], 0);
            // Restart evidence can outlive an otherwise identical failed tool call.
            // Install each record independently in the fixture's writer transaction.
            for (evidence, statement) in [
                ("permit", "INSERT INTO zeek_effect_permits(operation_id,invocation_id,attempt_id,
                     native_digest,permission_revision,read_only)
                     SELECT ?1,invocation_id,id,'fixture',1,0 FROM zeek_attempts WHERE execution_key='write'"),
                ("approval", "INSERT INTO zeek_approvals(id,version,operation_id,request_version,
                     run_id,status,snapshot_json)
                     SELECT 'pending',1,id,1,run_id,'pending','{}' FROM zeek_operations WHERE id=?1"),
                ("intent", "INSERT INTO zeek_file_intents(operation_id,path,before_digest,
                     before_artifact_id,recovery_json)
                     SELECT ?1,'note.txt',json_extract(snapshot_json,'$.digest'),id,'{}' FROM zeek_artifacts LIMIT 1"),
                ("snapshot", "INSERT INTO zeek_capture_links(snapshot_id,working_copy_id,run_id,generation,
                     stage,operation_id,owner_digest,created_at)
                     SELECT s.id,json_extract(o.snapshot_json,'$.execution_context.working_copy_id'),
                     o.run_id,o.generation,'before',o.id,'fixture',o.created_at
                     FROM zeek_operations o CROSS JOIN zeek_snapshots s WHERE o.id=?1 LIMIT 1"),
                ("history", "INSERT INTO zeek_history_runs
                     SELECT r.id,r.session_id,r.config_snapshot_id,'origin','config',1,'held'
                     FROM zeek_runs r JOIN zeek_operations o ON o.run_id=r.id WHERE o.id=?1"),
                ("dispatch", "INSERT INTO zeek_processes(id,version,created_at,updated_at,run_id,
                     operation_id,status,snapshot_json) SELECT 'starting',1,created_at,updated_at,run_id,id,
                     'starting','{}' FROM zeek_operations WHERE id=?1"),
                ("resolution", "INSERT INTO zeek_operation_resolutions VALUES('resolution',?1,'{}')"),
                ("bound message", "UPDATE zeek_messages SET content_json=json_set(content_json,
                     '$[0].data.operation_id',?1) WHERE role='tool'"),
                ("ambiguous receipt", "UPDATE zeek_messages SET content_json=json_remove(content_json,
                     '$[0].data.operation_id') WHERE role='tool' AND ?1 IS NOT NULL"),
                ("different result", "UPDATE zeek_messages SET content_json=json_set(content_json,
                     '$[0].data.status','starting') WHERE role='tool' AND ?1 IS NOT NULL"),
                ("another tool", "UPDATE zeek_messages SET content_json=json_set(content_json,'$[0].tool_name','edit')
                     WHERE role='tool' AND attempt_id IN (SELECT t.id FROM zeek_attempts t JOIN zeek_operations o
                     ON o.run_id=t.run_id AND o.logical_key=t.execution_key WHERE o.id=?1)"),
            ] {
                db.execute_batch("SAVEPOINT evidence")?;
                assert_eq!(db.execute(statement, [id])?, 1, "{evidence}");
                assert_eq!(changes()?["active_operations"], 1, "{evidence}");
                db.execute_batch("ROLLBACK TO evidence; RELEASE evidence")?;
            }
            db.execute("UPDATE zeek_operations SET status='unknown',
                snapshot_json=json_set(snapshot_json,'$.status','unknown') WHERE id=?1", [id])?;
            assert_eq!(changes()?["unknown_operations"], 1);
            Ok(())
        }).await
    }).await
}

#[tokio::test]
async fn a_native_file_write_uses_only_the_bound_receipt_artifacts() {
    use zeekagent_storage::{artifacts, effects::Plan};
    setup(async|svc|{
        let lease=activate(svc).await?;
        let own=lease.clone();
        let op=svc.write(move|db,req|{
            let op=effects::register(db,req,Owner::Run(&own),Plan{
                key:"write",invocation:None,action:json!({"tool":"write_file","arguments":{"path":"note.txt"}}),
                target:json!({"workspace_id":own.workspace_id,"path":"note.txt"}),
                context:json!({"working_copy_id":own.working_copy_id,"mode":"trusted_local"}),permission_epoch:1
            })?;
            let id=op["id"].as_str().unwrap();
            db.execute("UPDATE zeek_operations SET status='running',version=2,claim_token=?1,
                  snapshot_json=json_set(snapshot_json,'$.version',2,'$.status','running') WHERE id=?2",
                   [&own.token,id])?;
            Ok(id.to_owned())
        }).await?;
        let own=lease.clone();
        let bytes=b"\xff\xfea\x00\n\x00";
        let art=artifacts::prepare_output(svc.store,Owner::Run(&lease),&op,"note.txt",
            "application/octet-stream",bytes,100)?;
        let id=art.id().to_owned();
        svc.write(move|db,req|{
            artifacts::attach(db,req,Owner::Run(&own),&art,json!({"file_state":"after","path":"note.txt"}))?;
            effects::settle(db,req,Owner::Run(&own),&op,effects::Outcome::Succeeded,
                json!({"operation_id":op,"path":"note.txt","status":"created","before_digest":null,
                    "digest":art.digest(),"before_artifact_id":null,"after_artifact_id":art.id()}))?;
            Ok(())
        }).await?;
        let file=diff(svc,&lease,&[]).await?;
        assert_eq!(file["after_artifact_id"],id);
        assert_eq!(file["added_lines"],1);
        assert!(file["diff"].as_str().unwrap().contains("+a\n"));
        Ok(())
    }).await;
}

#[tokio::test]
async fn binary_outputs_return_a_reason_without_treating_them_as_text() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        change(svc, &lease, "binary", b"old\n", b"\x00\xffprivate").await?;
        let reply = diff(svc, &lease, &[("view", "full")]).await?;
        assert_eq!(reply["omitted_reason"], "binary");
        assert_eq!(reply["binary"], true);
        assert!(!reply.to_string().contains("private"));
        Ok(())
    })
    .await;
}

type GitOutput = std::result::Result<(Value, Option<[Vec<u8>; 2]>), u16>;

fn local_git(
    _root: &Path,
    _identity: &Value,
    denied: &[std::path::PathBuf],
    _reserved: &[std::path::PathBuf],
    target: Option<(&str, &str)>,
) -> GitOutput {
    assert_eq!(denied.len(), 2);
    let mut data = json!({"state":"ready","branch":"main","head":null,"revision":format!("sha256:{}","a".repeat(64)),
        "files":[{"path":"a","area":"untracked","status":"??"},{"path":"b","area":"untracked","status":"??"}]});
    let bytes = target.map(|(path, area)| {
        assert_eq!(area, "untracked");
        data["selection"] = json!({"path":path,"diff":"","binary":false,"truncated":false});
        [vec![], b"recorded\n".to_vec()]
    });
    Ok((data, bytes))
}

#[tokio::test]
async fn git_inventory_has_version_bound_pages() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let key = lease.workspace_id.unwrap();
        let request = |tag: &str| {
            let mut req = svc.command("getWorkspaceGitChanges");
            req.path.insert("workspace_id".into(), key.clone());
            req.query.insert("limit".into(), "1".into());
            if !tag.is_empty() {
                req.query.insert("revision".into(), tag.into());
            }
            req
        };
        let data = execution::read_git(svc.store, request(""), local_git)
            .await?
            .body;
        assert_eq!(data["total"], 2);
        assert_eq!(data["next_offset"], 1);
        assert_eq!(data["files"].as_array().unwrap().len(), 1);
        let stale = request(&format!("sha256:{}", "0".repeat(64)));
        assert_eq!(
            execution::read_git(svc.store, stale, local_git)
                .await
                .unwrap_err()
                .status,
            409
        );
        Ok(())
    })
    .await;
}

#[tokio::test]
async fn git_document_pages_preserve_saved_bytes_but_reject_registration_changes() {
    setup(async |svc| {
        let lease = activate(svc).await?;
        let key = lease.workspace_id.unwrap();
        let request = |token: &str| {
            let mut req = svc.command("getWorkspaceGitDiff");
            req.path.insert("workspace_id".into(), key.clone());
            req.query.insert("view".into(), "after".into());
            req.query.insert("path".into(), "a".into());
            req.query.insert("area".into(), "untracked".into());
            if !token.is_empty() {
                req.query.insert("document_id".into(), token.into());
            }
            req
        };
        let data = execution::read_git(svc.store, request(""), local_git)
            .await?
            .body;
        let id = data["page"]["document_id"].as_str().unwrap();
        let page = execution::read_git(svc.store, request(id), |_, _, _, _, _| {
            panic!("must not reopen Git")
        })
        .await?
        .body;
        assert_eq!(page["page"]["rows"][0]["content"], "recorded");
        svc.write(|db, _| {
            db.execute(
                "UPDATE zeek_workspaces SET location_epoch=location_epoch+1",
                [],
            )?;
            Ok(())
        })
        .await?;
        assert_eq!(
            execution::read_git(svc.store, request(id), local_git)
                .await
                .unwrap_err()
                .status,
            409
        );
        Ok(())
    })
    .await;
}
