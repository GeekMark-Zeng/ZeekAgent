use super::*;
use std::collections::BTreeMap;
use zeekagent_storage::verification::{Reservation, Resume};

/// Every dispatch has one durable predecessor. A byte-for-byte equivalent
/// replay receives only a confirmed reply. Unknown requests cannot run twice.
pub(super) struct Journal<'a> {
    store: &'a Store,
    pub lease: Arc<Lease>,
    pub invocation: String,
    cancel: &'a Cancellation,
    context: String,
    original: &'a Materialized,
    origin: offers::Origin<'a>,
    next: u64,
    repeated: BTreeMap<String, usize>,
}

pub(super) enum Answer {
    Calls { calls: Vec<ToolCall> },
    Terminal(Value),
}

impl<'a> Journal<'a> {
    pub fn new(
        store: &'a Store,
        lease: Arc<Lease>,
        original: &'a Materialized,
        origin: offers::Origin<'a>,
        cancel: &'a Cancellation,
    ) -> Self {
        Self {
            store,
            lease,
            invocation: original.plan().observer.invocation_id.clone(),
            cancel,
            context: context(original),
            original,
            origin,
            next: 0,
            repeated: BTreeMap::new(),
        }
    }

    async fn begin(&mut self, identity: &Value) -> Result<(String, Resume)> {
        if self.cancel.cancelled() {
            return Err(invalid());
        }
        let key = format!("verify/{}/{}", self.invocation, self.next);
        let ordinal = self.next;
        self.next = ordinal.checked_add(1).ok_or_else(invalid)?;
        let fingerprint = digest(&json!([self.context, identity]));
        let actor = self.invocation.clone();
        let lease = self.lease.clone();
        let req = call(self.store, "openReviewStep");
        let resume = self
            .store
            .write(move |db| {
                verification::reserve_step(db, &req, &lease, &actor, ordinal, &fingerprint)
            })
            .await?;
        Ok((key, resume))
    }

    async fn settle(&self, slot: Reservation, reply: Value) -> Result<Value> {
        let lease = self.lease.clone();
        let req = call(self.store, "confirmReviewStep");
        self.store
            .write(move |db| {
                verification::settle_step(db, &req, &lease, slot, &reply)?;
                Ok(reply)
            })
            .await
    }

    pub fn request(
        &self,
        surface: &Surface,
        initial: Option<Value>,
        changes: Option<Value>,
    ) -> prompt::Request {
        prompt::request(surface, self.original, &self.context, initial, changes)
    }

    pub async fn started_with(&self, protocol: &Value) -> Result<bool> {
        let fingerprint = digest(&json!([self.context, protocol]));
        let lease = self.lease.clone();
        let actor = self.invocation.clone();
        let req = call(self.store, "reviewFirstStep");
        self.store
            .read(move |db| verification::started_with(db, &req, &lease, &actor, &fingerprint))
            .await
    }

    pub async fn generate(
        &mut self,
        host: &impl ReviewHost,
        request: &prompt::Request,
    ) -> Result<Answer> {
        let (key, resume) = self.begin(&request.protocol).await?;
        let response = match resume {
            Resume::Recorded(reply) => reply,
            Resume::Begin(slot) => {
                let response = match host
                    .generate(
                        self.lease.clone(),
                        &self.invocation,
                        &request.model,
                        &key,
                        self.cancel,
                    )
                    .await
                {
                    Ok(response) => response,
                    Err(error) if error.code == "model_failed" && !self.cancel.cancelled() => {
                        let blocked = prompt::block("The reviewer response did not complete.");
                        self.settle(slot, json!({"terminal":blocked})).await?;
                        return Ok(Answer::Terminal(blocked));
                    }
                    Err(error) => return Err(error),
                };
                // Keep typed, completed proposals only. Neither reasoning nor
                // provider transport payloads belong in the progress log.
                let data = match response.completion {
                    Completion::Completed { tool_calls } if tool_calls.is_empty() => {
                        let mut terminal = parse_submission(&response.text).unwrap_or_else(|_| {
                            prompt::block("The reviewer did not submit a structured result.")
                        });
                        if let Some(proposal) = terminal.as_object_mut() {
                            request.criteria.resolve(proposal);
                        }
                        json!({"terminal":terminal})
                    }
                    Completion::Completed { tool_calls } => {
                        let calls = tool_calls
                            .into_iter()
                            .map(|mut call| {
                                if call.name == prompt::SUBMIT {
                                    request.criteria.resolve(&mut call.arguments);
                                }
                                json!({
                                    "id":call.call_id,"name":call.name,"arguments":call.arguments
                                })
                            })
                            .collect::<Vec<_>>();
                        json!({"calls":calls})
                    }
                    Completion::Failed { .. } | Completion::Incomplete { .. } => {
                        json!({"terminal":prompt::block("The reviewer response did not complete.")})
                    }
                };
                self.settle(slot, data).await?
            }
        };
        if let Some(terminal) = response.get("terminal") {
            return Ok(Answer::Terminal(terminal.clone()));
        }
        let mut calls = Vec::new();
        let mut identities = BTreeSet::new();
        for call in response["calls"].as_array().ok_or_else(invalid)? {
            let id = call["id"]
                .as_str()
                .filter(|s| !s.trim().is_empty())
                .ok_or_else(invalid)?;
            if !identities.insert(id) {
                return Err(invalid());
            }
            calls.push(ToolCall {
                call_id: id.into(),
                name: call["name"].as_str().ok_or_else(invalid)?.into(),
                arguments: call["arguments"].as_object().ok_or_else(invalid)?.clone(),
            });
        }
        if calls.is_empty() {
            return Err(invalid());
        }
        Ok(Answer::Calls { calls })
    }

    pub async fn inspect(
        &mut self,
        host: &impl ReviewHost,
        surface: &Surface,
        tool: &ToolCall,
    ) -> Result<Option<Message>> {
        self.issue(host, surface, tool, None).await
    }

    pub async fn project(
        &mut self,
        host: &impl ReviewHost,
        surface: &Surface,
        tool: &ToolCall,
        name: &str,
    ) -> Result<Option<Message>> {
        self.issue(host, surface, tool, Some(name)).await
    }

    async fn issue(
        &mut self,
        host: &impl ReviewHost,
        surface: &Surface,
        tool: &ToolCall,
        project: Option<&str>,
    ) -> Result<Option<Message>> {
        let signature = digest(&json!([tool.name, tool.arguments]));
        let count = self.repeated.entry(signature.clone()).or_default();
        if *count >= 2 {
            return Ok(None);
        }
        *count += 1;
        let identity = match project {
            Some(name) => json!(["project", name, tool.call_id, signature]),
            None => json!(["inspect", tool.call_id, signature]),
        };
        let (mut key, resume) = self.begin(&identity).await?;
        if let Some(name) = project {
            key.push_str("/project-check/");
            key.push_str(name);
        }
        let response = match resume {
            Resume::Recorded(reply) => reply,
            Resume::Begin(slot) => {
                let mut result = match surface.resolve(tool) {
                    Ok(_) => {
                        host.inspect(
                            self.lease.clone(),
                            &self.invocation,
                            tool,
                            &key,
                            self.cancel,
                        )
                        .await?
                    }
                    Err(_) => {
                        json!({"error":"This check is unavailable in the read-only assignment."})
                    }
                };
                // Persist the offer alongside this exact step. A resumed reviewer
                // must not see assertions from later checks as earlier evidence.
                if project.is_none()
                    && matches!(tool.name.as_str(), "run_validation" | "run_browser")
                    && result.get("error").is_none()
                    && let Some(process) = result["process_id"].as_str()
                    && let Ok(Some(offer)) = self
                        .origin
                        .observe(
                            self.store,
                            self.lease.clone(),
                            self.original,
                            process,
                            &self.context,
                        )
                        .await
                {
                    result["verification"] = offer;
                }
                self.settle(slot, json!({"result":result})).await?
            }
        };
        let payload = response.get("result").ok_or_else(invalid)?;
        Ok(Some(Message::Tool {
            call_id: tool.call_id.clone(),
            content: vec![Content::Text(payload.to_string())],
            failed: payload.get("error").is_some(),
        }))
    }
}
