use super::*;
use crate::execution::Lease;
use sha2::{Digest, Sha256};
use zeekagent_context::{View, estimate};
use zeekagent_models::{Binding, Content, Message, ModelRequest, Parameter};

/// Supplied by the job that builds the input. Never infer a billing category
/// from message text or from model-generated calls.
#[derive(Clone, Copy, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Activity {
    Intent,
    Implementation,
    Repair,
    Verification,
    Delivery,
    Agent,
}

/// Frame the actual projection, including tool definitions and image bytes.
/// A durable context contains references and a digest, never another copy
/// of the provider request, generated answers or opaque continuations.
pub struct Capture {
    summary_digest: Option<String>,
    estimate: Value,
    working: Option<zeekagent_context::WorkingStats>,
    messages: Vec<Value>,
    memory: Vec<Value>,
    instructions: instructions::Sources,
    digest: String,
    system: u64,
    tools: u64,
    history: u64,
}

fn push(hash: &mut Sha256, bytes: &[u8]) {
    hash.update((bytes.len() as u64).to_be_bytes());
    hash.update(bytes);
}

fn parts(hash: &mut Sha256, data: &[Content]) {
    hash.update((data.len() as u64).to_be_bytes());
    for segment in data {
        match segment {
            Content::Text(value) => {
                hash.update([0]);
                push(hash, value.as_bytes())
            }
            Content::Image {
                bytes,
                media_type,
                detail,
            } => {
                hash.update([1]);
                push(hash, media_type.as_bytes());
                push(hash, detail.explicit().unwrap_or("auto").as_bytes());
                push(hash, bytes)
            }
        }
    }
}

impl Capture {
    pub fn new(request: &ModelRequest) -> Result<Self> {
        let mut hash = Sha256::new();
        push(&mut hash, b"zeek.native-input/1");
        let mut history = 0u64;
        let mut results = 0u64;
        let mut system = 0u64;
        let mut tools = 0u64;
        for msg in &request.messages {
            let n = estimate(msg);
            match msg {
                Message::System(s) => {
                    hash.update([0]);
                    push(&mut hash, s.as_bytes());
                    system = system.saturating_add(n)
                }
                Message::RuntimeContext(s) => {
                    hash.update([1]);
                    push(&mut hash, s.as_bytes());
                    system = system.saturating_add(n)
                }
                Message::User(v) => {
                    hash.update([2]);
                    parts(&mut hash, v);
                    history = history.saturating_add(n)
                }
                Message::Tool {
                    call_id,
                    content,
                    failed,
                } => {
                    results = results.saturating_add(n);
                    hash.update([3, u8::from(*failed)]);
                    push(&mut hash, call_id.as_bytes());
                    parts(&mut hash, content);
                    history = history.saturating_add(n);
                }
                Message::Assistant { text, calls } => {
                    hash.update([4]);
                    push(&mut hash, text.as_bytes());
                    hash.update((calls.len() as u64).to_be_bytes());
                    for call in calls {
                        push(&mut hash, call.call_id.as_bytes());
                        push(&mut hash, call.name.as_bytes());
                        push(&mut hash, &serde_json::to_vec(&call.arguments)?);
                    }
                    history = history.saturating_add(n);
                }
            }
        }
        for tool in &request.tools {
            let schema = serde_json::to_vec(&tool.parameters)?;
            hash.update([
                5,
                match tool.strict {
                    Parameter::Omitted => 0,
                    Parameter::Null => 1,
                    Parameter::Value(false) => 2,
                    Parameter::Value(true) => 3,
                },
            ]);
            push(&mut hash, tool.name.as_bytes());
            push(&mut hash, tool.description.as_bytes());
            push(&mut hash, &schema);
            let size = tool.name.len() + tool.description.len() + schema.len();
            tools = tools.saturating_add((size as u64).div_ceil(3) + 12);
        }
        // Collect only the public names, never arguments, schemas or contents.
        // Tool results are a subset of session messages, not an extra charge.
        let names = request
            .tools
            .iter()
            .map(|tool| tool.name.as_str())
            .collect::<Vec<_>>();
        let estimate = json!({
            "code":"context_token_estimate","severity":"info",
            "message":"Local input estimate. Message totals include tool results.",
            "details":{
                "message_tokens":system.saturating_add(history),"system_tokens":system,
                "conversation_tokens":history,"tool_result_tokens":results,"tool_tokens":tools,
                "tool_names":names,"tools_parameter_present":!request.tools.is_empty(),
                "accounting_scope":"observed_request_estimate_not_provider_usage"
            }
        });
        Ok(Self {
            summary_digest: None,
            working: None,
            estimate,
            messages: Vec::new(),
            memory: Vec::new(),
            instructions: Default::default(),
            digest: format!("sha256:{:x}", hash.finalize()),
            system,
            tools,
            history,
        })
    }
    pub fn sources(mut self, view: &View, ids: &[String]) -> Result<Self> {
        let chosen: std::collections::HashSet<_> = ids.iter().collect();
        for source in view.groups().iter().flat_map(|g| g.sources()) {
            if chosen.contains(&source.message_id) {
                self.messages.push(
                    json!({"id":source.message_id,"version":source.version,"digest":source.digest}),
                );
            }
        }
        if self.messages.len() != chosen.len() {
            return Err(Error::invalid("Unknown conversation source."));
        }
        Ok(self)
    }
    pub fn with_summaries(mut self, view: &crate::inference::context::WorkingView) -> Self {
        self.summary_digest = view.summary_digest.clone();
        self
    }
    pub fn with_working(mut self, stats: zeekagent_context::WorkingStats) -> Self {
        self.working = Some(stats);
        self
    }

    pub fn with_activity(mut self, activity: Activity) -> Self {
        self.estimate["details"]["activity"] = json!(activity);
        self
    }

    pub fn with_memory(mut self, items: Vec<Value>) -> Self {
        self.memory = items;
        self
    }
    pub fn with_instructions(mut self, sources: instructions::Sources) -> Self {
        self.instructions = sources;
        self
    }
    pub fn record(
        self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        actor: &str,
        attempt: &str,
        binding: &Binding,
    ) -> Result<()> {
        let profile = binding.model().ok_or_else(Error::unavailable)?;
        let model = binding.model_ref().ok_or_else(Error::unavailable)?;
        let epoch = lease.configuration["context_epoch"]
            .as_u64()
            .ok_or_else(Error::unavailable)?;
        let v: i64 = db.query_row(
            "UPDATE zeek_sessions SET context_revision=context_revision+1
            WHERE id=? AND active_run_id=? AND deleted_at IS NULL RETURNING context_revision",
            [&lease.session_id, &lease.run_id],
            |r| r.get(0),
        )?;
        let id = new_id("context");
        let raw = self
            .system
            .saturating_add(self.tools)
            .saturating_add(self.history);
        let mut diagnostics = vec![self.estimate];
        if let Some(stats) = self.working {
            diagnostics.push(json!({"code":"working_context","severity":"info",
                "message":"This actor's retained working context. Savings are local estimates.",
                "details":stats}));
        }
        let instructions = self.instructions.publish(db, req, lease, actor)?;
        if let Some(expected) = &self.summary_digest {
            summaries::validate(db, &lease.session_id, epoch, expected)?;
            diagnostics.push(json!({"code":"context_summary_reused","severity":"info",
                "message":"Verified historical summaries were included as quoted conversation history."}));
        }
        let mut context = json!({"id":id,"version":v,"session_id":lease.session_id,"context_epoch":epoch,
          "created_at":req.now,"updated_at":req.now,"invocation_id":actor,"attempt_id":attempt,
          "model_ref":model,"context_window_tokens":profile.context_window_tokens,
          "reasoning_effort":profile.reasoning_effort,"max_output_tokens":profile.max_output_tokens,
          "max_input_tokens":profile.input_capacity(profile.max_output_tokens),
          "kind":"observed","estimated_input_tokens":raw,"input_digest":self.digest,"diagnostics":diagnostics,
          "usage":{"estimated":true,"source":"local_estimate","input_tokens":raw},
          "message_ids":self.messages.iter().map(|s|&s["id"]).collect::<Vec<_>>(),"message_sources":self.messages,
          "memory_ids":self.memory.iter().map(|s|&s["id"]).collect::<Vec<_>>(),"memory_sources":self.memory,
          "instruction_sources":instructions,"skill_names":[]});
        if db
            .prepare_cached("SELECT 1 FROM zeek_invocations WHERE id=? AND parent_id IS NULL")?
            .exists([actor])?
        {
            context["skill_names"] = json!(
                lease.configuration["selected_skills"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|s| s["name"].as_str())
                    .collect::<Vec<_>>()
            );
        }
        db.execute("INSERT INTO zeek_contexts(id,version,session_id,invocation_id,attempt_id,context_epoch,snapshot_json)
            VALUES(?,?,?,?,?,?,?)",params![id,v,lease.session_id,actor,attempt,epoch,context.to_string()])?;
        if let Some(expected) = self.summary_digest {
            db.execute(
                "INSERT INTO zeek_context_reuse(context_id,digest) VALUES(?,?)",
                params![id, expected],
            )?;
        }
        db.execute("INSERT INTO zeek_context_costs(context_id,system_tokens,tool_tokens,conversation_tokens,window_kind)
            VALUES(?,?,?,?,?)",params![id,self.system,self.tools,self.history,
            serde_json::to_value(profile.context_window_kind)?.as_str()])?;
        emit(
            db,
            req,
            "context.changed",
            json!({
                "context_id":id, "version":v, "reason":"model_input_observed",
                "source_message_ids":context["message_ids"], "memory_ids":context["memory_ids"]
            }),
            json!({
                "session_id":lease.session_id, "turn_id":lease.turn_id, "run_id":lease.run_id,
                "generation":lease.generation, "invocation_id":actor, "attempt_id":attempt
            }),
        )?;
        Ok(())
    }
}
