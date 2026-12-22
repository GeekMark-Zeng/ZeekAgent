//! Migration-time evidence only. A historical route is a ceiling on where
//! retained content may be sent, never authority to start a model or a job.
use super::*;
use crate::history::retained;

type Index = BTreeMap<String, Value>;

#[derive(Default)]
pub(super) struct Sources {
    mandates: Index,
    inputs: Index,
    plans: BTreeMap<String, Vec<String>>,
    delivered: BTreeMap<String, Vec<(String, String)>>,
    extensions: BTreeSet<String>,
    floors: BTreeMap<String, i64>,
}

fn identifier<'a>(entry: &'a Value, key: &str) -> Result<&'a str> {
    entry[key]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(denied)
}
fn insert(index: &mut Index, id: &str, value: Value) -> Result<()> {
    if index.insert(id.to_owned(), value).is_some() {
        return Err(denied());
    }
    Ok(())
}

fn restrict(routes: &mut Value, mandate: &Value) -> Result<()> {
    let allowed = object(&mandate["allowed_model_routes"])?;
    routes
        .as_object_mut()
        .ok_or_else(denied)?
        .retain(|id, hash| hash.is_string() && !id.is_empty() && *hash == allowed[id]);
    Ok(())
}

impl Sources {
    pub(super) fn load(db: &Connection) -> Result<Self> {
        let mut index = Self::default();
        retained(db, "zeek_hyper_mandates", |m| {
            let id = identifier(&m, "id")?;
            if m["status"] == "active" {
                insert(&mut index.mandates, id, m.clone())?;
            }
            Ok(())
        })?;
        retained(db, "zeek_hyper_inputs", |mut input| {
            let id = identifier(&input, "id")?.to_owned();
            let goal = identifier(&input, "objective_id")?.to_owned();
            // The text itself stays in the authenticated archive. Store only
            // its verified digest and the authorization joins in this index.
            if input["issuer_kind"] == "user" {
                input["verified"] = json!(
                    input["text"].is_string() && input["content_digest"] == digest(&input["text"])?
                );
                index.plans.entry(goal).or_default().push(id.clone());
            }
            input.as_object_mut().ok_or_else(denied)?.retain(|k, _| {
                matches!(
                    k.as_str(),
                    "id" | "issuer_kind"
                        | "objective_id"
                        | "input_revision"
                        | "request_epoch"
                        | "control_epoch"
                        | "work_item_id"
                        | "parent_input_id"
                        | "delivery_state"
                        | "mandate_revision"
                        | "verified"
                        | "content_digest"
                )
            });
            insert(&mut index.inputs, &id, input)
        })?;
        retained(db, "zeek_hyper_transitions", |t| {
            match (
                t["scope_kind"].as_str(),
                t["action"].as_str(),
                t["status"].as_str(),
            ) {
                (Some("objective"), Some("resume_after_restore"), Some("accepted")) => {
                    let rev = t["input_revision"].as_i64().ok_or_else(denied)?;
                    let floor = index
                        .floors
                        .entry(identifier(&t, "scope_id")?.to_owned())
                        .or_insert(1);
                    *floor = (*floor).max(rev);
                }
                (Some("input"), Some("extend_native_recipients"), Some("accepted")) => {
                    let id = identifier(&t, "scope_id")?;
                    if let Some(u) = index.inputs.get(id)
                        && t["id"] == format!("native_additions:{id}")
                        && t["cause_ref"] == id
                        && u["issuer_kind"] == "user"
                        && u["delivery_state"] == "addressed"
                        && u["objective_id"] == t["objective_id"]
                        && u["input_revision"] == t["expected_version"]
                        && u["request_epoch"] == t["database_epoch"]
                    {
                        index.extensions.insert(id.to_owned());
                    }
                }
                (Some("work_item"), Some("deliver_input"), Some("delivered")) => {
                    let task = identifier(&t, "scope_id")?;
                    let objective = identifier(&t, "objective_id")?;
                    index.delivered.entry(task.to_owned()).or_default().push((
                        objective.to_owned(),
                        identifier(&t, "cause_ref")?.to_owned(),
                    ));
                }
                _ => {}
            }
            Ok(())
        })?;
        Ok(index)
    }

    /// A goal-wide grant can cover multiple recipients, but must originate
    /// from the same user input in this goal, revision and revocation epoch.
    fn user_grant<'a>(&'a self, user: &Value, owner: &str) -> Option<&'a Value> {
        let id = user["id"].as_str()?;
        let m = self.mandates.get(&format!("mandate:{id}"))?;
        let scope = object(&m["scope_refs"]).ok()?;
        if user["issuer_kind"] != "user"
            || user["verified"] != true
            || m["issuer_ref"] != id
            || scope[0] != id
            || m["objective_id"] != user["objective_id"]
            || m["revocation_epoch"] != user["control_epoch"]
            || !m["revocation_epoch"].is_i64()
            || m["work_item_id"] != user["work_item_id"]
            || (!m["work_item_id"].is_null() && (m["work_item_id"] != owner || scope[1] != owner))
        {
            return None;
        }
        Some(m)
    }

    pub(super) fn authorized(
        &self,
        db: &Connection,
        config: &Value,
        run: &Value,
        assignment: &Value,
    ) -> Result<Value> {
        let empty = || Ok(json!({}));
        let current = &run["execution_limit"];
        let Some(owner) = current["work_item_id"].as_str() else {
            return empty();
        };
        let Some(key) = current["mandate_id"].as_str() else {
            return empty();
        };
        let Some(origin_id) = key.strip_prefix("mandate:") else {
            return empty();
        };
        let Some(origin) = self.inputs.get(origin_id) else {
            return empty();
        };
        let Some(mandate) = self.user_grant(origin, owner) else {
            return empty();
        };
        let Some(goal) = origin["objective_id"].as_str() else {
            return empty();
        };
        let Some(epoch) = origin["request_epoch"].as_str().filter(|s| !s.is_empty()) else {
            return empty();
        };
        let Some(revision) = origin["input_revision"].as_i64().filter(|v| *v > 0) else {
            return empty();
        };
        let floor = self.floors.get(goal).copied().unwrap_or(1);
        if revision < floor
            || mandate["version"] != current["mandate_revision"]
            || assignment["mandate_revision"] != current["mandate_revision"]
        {
            return empty();
        }
        let text: Option<String> = db.prepare_cached(
            "SELECT u.text FROM zeek_hyper_work_items t
             JOIN zeek_hyper_objectives g ON g.id=t.objective_id
             JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
             JOIN zeek_hyper_inputs u ON u.id=t.source_input_id AND u.objective_id=g.id AND u.issuer_kind='user'
             JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=t.workspace_id AND s.deleted_at IS NULL
             JOIN zeek_hyper_instructions h ON h.work_item_id=t.id AND h.run_id=t.run_id AND h.input_id=u.id
                 AND h.session_id=s.id AND h.objective_id=g.id
             JOIN zeek_messages m ON m.id=h.message_id AND m.owner_session_id=s.id
                 AND m.role='user' AND m.status='completed' AND m.source_ids=json_array(u.id)
                 AND m.version=h.message_version AND m.content_digest=h.message_digest
             WHERE t.id=? AND t.session_id=? AND t.run_id=? AND t.management_state='managed'
                 AND t.intent<>'stopped' AND g.intent<>'stopped' AND t.workspace_id=? AND t.development_id=?
                 AND u.id=? AND g.id=? AND u.input_revision=? AND t.input_revision=? AND m.turn_id=?"
        )?.query_row(params![owner,run["session_id"].as_str(),run["id"].as_str(),config["workspace_id"].as_str(),
            run["development_id"].as_str(),origin_id,goal,revision,assignment["input_revision"].as_i64(),
            run["turn_id"].as_str()],|r|r.get(0)).optional()?;
        let Some(text) = text else { return empty() };
        if origin["content_digest"] != digest(&json!(text))? {
            return empty();
        }

        let mut routes = json!({});
        if let Some(current) = current["allowed_model_routes"].as_object() {
            routes = Value::Object(current.clone())
        }
        restrict(&mut routes, mandate)?;
        // Recreate source_model_routes for every contributing planning input.
        let mut found = false;
        for id in self.plans.get(goal).into_iter().flatten() {
            let u = &self.inputs[id];
            let Some(v) = u["input_revision"].as_i64() else {
                return empty();
            };
            if u["request_epoch"] != epoch
                || !(floor..=revision).contains(&v)
                || (id != origin_id
                    && (!origin["work_item_id"].is_null() || !u["work_item_id"].is_null()))
            {
                continue;
            }
            let plans = origin["delivery_state"] != "addressed"
                && !matches!(
                    u["delivery_state"].as_str(),
                    None | Some(
                        "addressed"
                            | "status_report"
                            | "report_review"
                            | "workspace_profile"
                            | "workspace_registration"
                            | "coordination_preference"
                            | "work_item_settings"
                            | "delivery_reporting"
                    )
                );
            if plans || (id == origin_id && self.extensions.contains(id)) {
                let Some(grant) = self.user_grant(u, owner) else {
                    return empty();
                };
                restrict(&mut routes, grant)?;
                found |= id == origin_id;
            }
        }
        if !found {
            return empty();
        }
        // A later directed instruction can only narrow the intersection.
        for (objective, id) in self.delivered.get(owner).into_iter().flatten() {
            let Some(cmd) = self.inputs.get(id) else {
                return empty();
            };
            let Some(parent) = cmd["parent_input_id"]
                .as_str()
                .and_then(|id| self.inputs.get(id))
            else {
                return empty();
            };
            let Some(grant) = self.mandates.get(&format!("mandate:{id}")) else {
                return empty();
            };
            let scope = object(&grant["scope_refs"])?;
            if objective != goal
                || cmd["issuer_kind"] != "coordinator"
                || cmd["work_item_id"] != owner
                || cmd["objective_id"] != goal
                || parent["issuer_kind"] != "user"
                || parent["verified"] != true
                || parent["objective_id"] != goal
                || grant["objective_id"] != goal
                || grant["work_item_id"] != owner
                || grant["issuer_ref"] != parent["id"]
                || scope[0] != parent["id"]
                || scope[1] != owner
                || grant["version"] != cmd["mandate_revision"]
                || grant["revocation_epoch"] != cmd["control_epoch"]
            {
                return empty();
            }
            restrict(&mut routes, grant)?;
            let parent_id = identifier(parent, "id")?;
            if parent["delivery_state"] != "addressed" || self.extensions.contains(parent_id) {
                let Some(parent_grant) = self.user_grant(parent, owner) else {
                    return empty();
                };
                restrict(&mut routes, parent_grant)?;
            }
        }
        Ok(routes)
    }
}
