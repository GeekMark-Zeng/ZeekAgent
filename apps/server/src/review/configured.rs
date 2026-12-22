//! Project commands are issued by the host using the reviewer's restricted
//! journal. The model cannot choose the arguments or assert the exit status.
use super::*;
use zeekagent_verification::Status;

pub(super) struct Results {
    summary: Vec<Value>,
    pub failed: bool,
}

impl Results {
    pub fn include(self, view: &Materialized, request: &mut ModelRequest) {
        for text in view.project_prompts().iter().rev() {
            request.messages.insert(0, Message::System(text.clone()));
        }
        if !self.summary.is_empty() {
            request.messages.push(Message::RuntimeContext(format!(
                "Host project check results. Do not rerun them. Only applicable evidence may support the assignment.\n{}",
                json!(self.summary)
            )));
        }
    }
}

pub(super) async fn commands(
    host: &impl ReviewHost,
    lease: &Lease,
    view: &Materialized,
    journal: &mut journal::Journal<'_>,
) -> Result<Results> {
    let allowed = host
        .tools(lease)
        .into_iter()
        .filter(|tool| tool == "run_validation")
        .collect::<BTreeSet<_>>();
    let surface = Surface::new(Mode::Standard, allowed.clone(), allowed);
    let mut completed = std::collections::BTreeMap::new();
    let mut output = Results {
        summary: vec![],
        failed: false,
    };
    for (command, prior) in view.project_commands() {
        let (process, ok) = if let Some((pid, status)) = prior {
            (Value::String(pid), status == Status::Passed)
        } else if let Some(args) = command.approved.as_ref().and_then(Value::as_object) {
            let signature = digest(&json!(args));
            if let Some(prior) = completed.get(&signature) {
                Clone::clone(prior)
            } else {
                let proposal = ToolCall {
                    call_id: format!("project_{}", command.name),
                    name: "run_validation".into(),
                    arguments: args.clone(),
                };
                let reply = journal
                    .project(host, &surface, &proposal, &command.name)
                    .await?;
                let result = match reply {
                    Some(Message::Tool {
                        content,
                        failed: false,
                        ..
                    }) => match content.as_slice() {
                        [Content::Text(row)] => serde_json::from_str::<Value>(row)?,
                        _ => Value::Null,
                    },
                    _ => Value::Null,
                };
                let value = (
                    result["process_id"].clone(),
                    result["exit_code"] == 0
                        && result["termination"] == "completed"
                        && result["process_id"].is_string(),
                );
                completed.insert(signature, value.clone());
                value
            }
        } else {
            (Value::Null, false)
        };
        output.failed |= command.required && !ok;
        output
            .summary
            .push(json!({"name":command.name,"process_id":process,"completed":ok}));
    }
    Ok(output)
}
