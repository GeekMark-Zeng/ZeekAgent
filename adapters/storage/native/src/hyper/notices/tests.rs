use super::*;
use crate::Store;

struct Chat<'a> {
    db: &'a Connection,
    epoch: &'a str,
}

impl Chat<'_> {
    fn request(&self, op: &str) -> Call {
        let mut req = Call::new(op);
        req.epoch = self.epoch.to_owned();
        req.body = json!({"database_epoch":self.epoch});
        req
    }

    fn send(&self, req: Call) -> Result<Value> {
        Ok(super::super::handle(self.db, &req, &json!({}))?.body)
    }

    fn preferences(&self, key: &str, enabled: bool) -> Result<()> {
        let current = self.send(self.request("getHyperNotificationPreferences"))?;
        let mut req = self.request("updateHyperNotificationPreferences");
        req.version = current["version"].as_i64();
        req.body[key] = json!(enabled);
        self.send(req)?;
        Ok(())
    }

    fn marker(&self) -> Result<Value> {
        let mut req = self.request("getHyperConversation");
        req.path.insert("conversation_id".into(), "chat".into());
        req.query.insert("include_activity".into(), "true".into());
        Ok(self.send(req)?["unread"][0].clone())
    }

    fn read(&self, token: &Value) -> Result<()> {
        let mut req = self.request("markHyperConversationRead");
        req.path.insert("conversation_id".into(), "chat".into());
        req.body["token"] = token.clone();
        req.body["objective_id"] = json!("goal");
        self.send(req)?;
        Ok(())
    }

    fn counts(&self) -> Result<(u64, u64)> {
        let mut req = self.request("listHyperNotifications");
        req.query
            .insert("include_reminder_count".into(), "true".into());
        req.query.insert("limit".into(), "0".into());
        let response = self.send(req)?;
        Ok((
            response["unread_count"].as_u64().unwrap(),
            response["reminder_count"].as_u64().unwrap(),
        ))
    }

    fn report(&self, kind: &str) -> Result<Value> {
        reports::append(
            self.db,
            &self.request("report"),
            &json!({"id":"task","objective_id":"goal","workspace_id":"site","workspace_name":"Warehouse",
                "session_id":"session","run_id":"run","execution":{"generation":1}}),
            kind,
            &json!({"kind":kind,"summary":format!("Workspace {kind}")}),
        )
    }

    fn latest(&self) -> Result<Value> {
        let mut req = self.request("getHyperLatestProgressReport");
        req.path.insert("objective_id".into(), "goal".into());
        Ok(self.send(req)?["report"].clone())
    }
}

async fn exercise(check: impl FnOnce(Chat<'_>) -> Result<()> + Send + 'static) -> Result<()> {
    let dir = tempfile::tempdir().unwrap();
    let store = Store::open(dir.path().join("profile")).await?;
    let epoch = store.epoch().to_owned();
    store.write(move |db| {
        db.execute_batch(
            r#"INSERT INTO zeek_hyper_conversations(id,title,created_at,updated_at) VALUES('chat','Stock','1','1');
            INSERT INTO zeek_hyper_objectives(id,conversation_id,created_at,updated_at,version,title,intent,
                closure,control_epoch,context_epoch,input_revision,requirements_revision)
                VALUES('goal','chat','1','1',1,'Count','active','open',1,0,1,1);
            INSERT INTO zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text,request_json,created_at,
                delivery_json) VALUES('input','goal',1,'user','Count stock','{}','1','{}');
            INSERT INTO zeek_workspaces(id,version,created_at,updated_at,canonical_root,display_name,display_name_key,
                vcs_kind,root_identity) VALUES('site',1,'1','1','/site','Warehouse','warehouse','none','{}');
            INSERT INTO zeek_sessions(id,version,created_at,updated_at,workspace_id,title,permission_level,execution_mode)
                VALUES('session',1,'1','1','site','Warehouse','workspace_readonly','isolated');
            INSERT INTO zeek_graph_threads VALUES('thread','session','v1','digest','active');
            INSERT INTO zeek_config_snapshots VALUES('config','digest','{}','1');
            INSERT INTO zeek_turns(id,version,created_at,updated_at,session_id,ordinal,status,input_json)
                VALUES('turn',1,'1','1','session',1,'active','{}');
            INSERT INTO zeek_runs(id,version,created_at,updated_at,session_id,turn_id,thread_id,
                config_snapshot_id,generation,status,snapshot_json)
                VALUES('run',1,'1','1','session','turn','thread','config',1,'waiting_input',
                    '{"development_id":"dev","execution_limit":{"work_item_id":"task"}}');
            INSERT INTO zeek_hyper_work_items(id,objective_id,workspace_id,source_input_id,input_revision,
                proposal_index,version,state,management_state,intent,priority,created_at,
                session_id,development_id,run_id,detail_json)
                VALUES('task','goal','site','input',1,0,1,'dispatched','managed','active','normal','1',
                    'session','dev','run','{"location_epoch":1}');"#,
        )?;
        check(Chat { db, epoch: &epoch })
    }).await?;
    store.shutdown().await
}

#[tokio::test]
async fn a_hidden_progress_report_cannot_mask_an_earlier_question() -> Result<()> {
    exercise(|chat| {
        publish(
            chat.db,
            &chat.request("question"),
            "goal",
            "workspace_choice",
            "choice",
            "pending",
            &[],
        )?;
        let question = chat.marker()?;
        assert!(question["token"].is_string());
        chat.report("progress")?;
        let progress = chat.marker()?;
        assert_ne!(progress, question);
        chat.preferences("progress_in_conversation", false)?;
        assert_eq!(chat.marker()?, question);
        assert_eq!(chat.counts()?, (2, 1));
        chat.read(&question["token"])?;
        assert_eq!(chat.counts()?, (1, 0));
        chat.preferences("progress_in_conversation", true)?;
        assert_eq!(chat.marker()?, progress);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_stale_progress_token_cannot_clear_an_open_question_after_muting() -> Result<()> {
    exercise(|chat| {
        publish(
            chat.db,
            &chat.request("question"),
            "goal",
            "workspace_choice",
            "choice",
            "pending",
            &[],
        )?;
        let question = chat.marker()?;
        chat.report("progress")?;
        let progress = chat.marker()?;
        chat.preferences("progress_in_conversation", false)?;
        chat.read(&progress["token"])?;
        assert_eq!(chat.marker()?, question);
        assert_eq!(chat.counts()?, (2, 1));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn progress_preferences_publish_a_configuration_event_without_dispatch_updates() -> Result<()>
{
    exercise(|chat| {
        chat.preferences("progress_in_conversation", false)?;
        let (name, payload): (String, String) = chat.db.query_row(
            "SELECT type,payload_json FROM zeek_events ORDER BY sequence DESC LIMIT 1",
            [],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )?;
        assert_eq!(name, "configuration.changed");
        let payload: Value = serde_json::from_str(&payload)?;
        assert_eq!(payload["resource_kind"], "hyper_notification_preferences");
        assert_eq!(payload["progress_visibility_changed"], true);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn a_bulk_read_invalidates_the_reminder_count_once_in_other_windows() -> Result<()> {
    exercise(|chat| {
        chat.report("progress")?;
        chat.report("result")?;
        let token = chat.marker()?["token"].clone();
        chat.read(&token)?;
        chat.read(&token)?;
        let changed: i64 = chat.db.query_row(
            "SELECT count(*) FROM zeek_events e JOIN zeek_hyper_notifications n
               ON n.id=json_extract(e.payload_json,'$.notification_id')
               AND n.objective_id=json_extract(e.payload_json,'$.objective_id')
               AND n.read_revision=json_extract(e.payload_json,'$.semantic_revision')
             WHERE e.type='hyper.notification.changed' AND json_extract(e.payload_json,'$.database_epoch')=e.epoch",
            [], |r| r.get(0),
        )?;
        assert_eq!(changed, 1);
        assert_eq!(chat.counts()?, (0, 0));
        Ok(())
    }).await
}

#[tokio::test]
async fn reusing_a_consumed_receipt_cannot_clear_newly_unmuted_progress() -> Result<()> {
    exercise(|chat| {
        chat.report("progress")?;
        let progress = chat.marker()?;
        chat.preferences("progress_in_conversation", false)?;
        chat.report("result")?;
        let receipt = chat.marker()?["token"].clone();
        chat.read(&receipt)?;
        chat.preferences("progress_in_conversation", true)?;
        chat.read(&receipt)?;
        assert_eq!(chat.marker()?, progress);
        Ok(())
    })
    .await
}

#[tokio::test]
async fn reading_a_visible_result_preserves_muted_progress_for_reopening() -> Result<()> {
    exercise(|chat| {
        chat.report("progress")?;
        let progress = chat.marker()?;
        chat.preferences("progress_in_conversation", false)?;
        chat.report("result")?;
        chat.read(&chat.marker()?["token"])?;
        assert!(chat.marker()?.is_null());
        assert_eq!(chat.counts()?, (1, 0));
        chat.preferences("progress_in_conversation", true)?;
        assert_eq!(chat.marker()?, progress);
        assert_eq!(chat.counts()?, (1, 1));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn silencing_stage_badges_never_hides_messages_or_counts_a_read_question() -> Result<()> {
    exercise(|chat| {
        publish(
            chat.db,
            &chat.request("stage"),
            "goal",
            "stage",
            "message",
            "recorded",
            &[json!({"id":"message","kind":"message"})],
        )?;
        let stage = chat.marker()?;
        chat.preferences("progress_in_conversation", false)?;
        chat.preferences("stage_badge", false)?;
        assert_eq!(chat.marker()?, stage);
        publish(
            chat.db,
            &chat.request("question"),
            "goal",
            "workspace_choice",
            "choice",
            "pending",
            &[],
        )?;
        assert_eq!(chat.counts()?, (2, 1));
        let mut req = chat.request("markHyperNotificationRead");
        req.path.insert(
            "notification_id".into(),
            field(&chat.marker()?, "message_id")?.into(),
        );
        req.body["semantic_revision"] = json!(1);
        chat.send(req)?;
        assert_eq!(chat.counts()?, (1, 0));
        chat.preferences("stage_badge", true)?;
        assert_eq!(chat.counts()?, (1, 1));
        Ok(())
    })
    .await
}

#[tokio::test]
async fn the_preview_uses_only_progress_from_the_current_live_execution() -> Result<()> {
    exercise(|chat| {
        let progress = chat.report("progress")?;
        chat.report("result")?;
        assert_eq!(chat.latest()?["id"], progress["id"]);
        chat.db
            .execute("UPDATE zeek_runs SET generation=2 WHERE id='run'", [])?;
        assert!(chat.latest()?.is_null());
        Ok(())
    })
    .await
}

#[tokio::test]
async fn completed_execution_drops_only_the_preview() -> Result<()> {
    exercise(|chat| {
        let progress = chat.report("progress")?;
        assert_eq!(chat.latest()?["id"], progress["id"]);
        chat.db
            .execute("UPDATE zeek_runs SET status='succeeded' WHERE id='run'", [])?;
        assert!(chat.latest()?.is_null());
        assert_eq!(chat.counts()?, (1, 1));
        Ok(())
    })
    .await
}
