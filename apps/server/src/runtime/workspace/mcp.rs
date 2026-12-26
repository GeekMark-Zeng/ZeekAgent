//! A model proposes one MCP tool call. The host, not the model, owns
//! any subsequent user decisions and the protocol's private continuation.
use super::*;
use zeekagent_storage::configuration::mcp_rounds::{self, Progress, Task};

impl Runs {
    pub(in crate::runtime) async fn mcp_input_boundary(&self, frame: Frame) -> Result<Frame> {
        if !frame.owner.run["pending_input_ids"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
        {
            return Ok(frame);
        }
        let req = call(&self.store, "applyMcpAnswers");
        self.store
            .write(move |db| {
                let mut frame = frame;
                verification::supersede(db, &req, &frame.owner, &frame.invocation)?;
                let update = execution::boundary(db, &req, &frame.owner, true)?;
                frame.owner = Arc::new(update.lease);
                // A separate steering input still changes the scope. It must
                // never be substituted for an answer addressed to another round.
                delegations::track_inputs(db, &req, &frame.owner)?;
                journal::save(db, &req, &frame)?;
                Ok(frame)
            })
            .await
    }

    pub(in crate::runtime) async fn mcp_tool(
        &self,
        frame: Frame,
        proposal: ToolCall,
        request: Request,
        stop: &Cancellation,
    ) -> Result<Option<Frame>> {
        let name = request.name.clone();
        let job = Job {
            owner: frame.owner.clone(),
            invocation: frame.invocation.clone(),
            key: frame.cursor.tool_key(),
            public_call: None,
            suite_source: None,
            read_only: false,
        };
        let _target = if job.owner.workspace_id.is_some() {
            match job.target(&self.store, &name).await {
                Ok(target) => Some(target),
                Err(e) if matches!(e.status, 400 | 403 | 404 | 422) => {
                    return self
                        .observe(frame, proposal, Observation::error(&name, &e.message))
                        .await;
                }
                Err(e) => return Err(e),
            }
        } else {
            None
        };
        let task = Task {
            lease: job.owner,
            actor: job.invocation,
            key: job.key,
            call_id: proposal.call_id.clone(),
            request,
        };
        let req = call(&self.store, "dispatchMcpRound");
        match mcp_rounds::execute(&self.store, req, task, stop).await? {
            Progress::Pending => Ok(None),
            Progress::Startup(startup) => {
                let req = call(&self.store, "requestMcpConnection");
                self.store
                    .write(move |db| {
                        let reason = startup.enqueue(db, &req)?;
                        let result = Observation::error(&name, &reason);
                        tools::observe(db, &req, frame, &proposal, result)
                    })
                    .await
            }
            Progress::Denied(reason) => {
                self.observe(frame, proposal, Observation::error(&name, &reason))
                    .await
            }
            Progress::Received(receipt) => {
                let req = call(&self.store, "settleMcpRound");
                self.store
                    .write(move |db| {
                        let checkpoint = frame.cursor.checkpoint().map_err(|_| invalid())?;
                        let Some(item) = receipt.settle(db, &req, &frame.owner, checkpoint)? else {
                            return Ok(None);
                        };
                        tools::publish(
                            db,
                            &req,
                            frame,
                            &proposal,
                            &item.attempt,
                            Observation {
                                name,
                                value: item.value,
                                failed: item.failed,
                            },
                        )
                    })
                    .await
            }
        }
    }
}
