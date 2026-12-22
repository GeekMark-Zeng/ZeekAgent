//! Redirects are separate, checked operations. Only the terminal hop becomes
//! the model's answer. Prior redirect receipts are reused across approval waits.
use super::*;
use std::collections::BTreeSet;
use zeekagent_storage::effects::web::{self, Hop};

fn invalid_url(name: &str) -> Progress {
    Progress::Skip(Observation::error(
        name,
        "Use an absolute HTTP URL without credentials.",
    ))
}

impl Runs {
    pub(super) async fn web_task(
        &self,
        job: Job,
        mut request: Request,
        stop: &Cancellation,
    ) -> Result<Progress> {
        let name = request.name;
        let limits = web::limits(&job.owner)?;
        let mut seen = BTreeSet::new();
        for index in 0..=limits.max_redirects {
            if stop.cancelled() {
                return Err(invalid());
            }
            if name == "web_fetch" {
                let Some(url) = request.arguments["url"].as_str() else {
                    return Ok(invalid_url(&name));
                };
                let Ok(url) = zeekagent_network::normalize(url) else {
                    return Ok(invalid_url(&name));
                };
                if !seen.insert(url) {
                    return Ok(Progress::Skip(Observation::error(
                        &name,
                        "The redirect chain contains a loop.",
                    )));
                }
            }
            let owner = job.owner.clone();
            let actor = job.invocation.clone();
            let public_call = job.public_call.clone();
            let key = format!("{}/web/{index}", job.key);
            let tool = name.clone();
            let args = request.arguments.clone();
            let req = call(&self.store, "admitWebRead");
            let outcome = self
                .store
                .write(move |db| {
                    web::admit(
                        db,
                        &req,
                        &owner,
                        web::Proposal {
                            actor: &actor,
                            public_call: public_call
                                .as_ref()
                                .map(|(id, name)| (id.as_str(), name.as_str())),
                            key: &key,
                            tool: &tool,
                            args: &args,
                            read_only: job.read_only,
                        },
                    )
                })
                .await;
            let hop = match outcome {
                Ok(step) => step,
                Err(error) if (400..500).contains(&error.status) => {
                    return Ok(Progress::Skip(Observation::error(&name, &error.message)));
                }
                Err(error) => return Err(error),
            };
            let location = match hop {
                Hop::Waiting => return Ok(Progress::Pending),
                Hop::Refused(reason) => {
                    return Ok(Progress::Skip(Observation::error(&name, &reason)));
                }
                Hop::Redirect(url) => url,
                Hop::Dispatch(task) => {
                    let output = task.send(&self.store, &job.owner, stop).await;
                    let next = output.redirect().map(str::to_string);
                    let receipt = Receipt {
                        name: name.clone(),
                        operation: output.operation.clone(),
                        attempt: output.attempt.clone(),
                        result: ResultKind::Web(Box::new(output)),
                    };
                    let Some(next) = next else {
                        return Ok(Progress::Finished(receipt));
                    };
                    let active = job.owner.clone();
                    let req = call(&self.store, "recordWebRedirect");
                    let recorded = self
                        .store
                        .write(move |db| {
                            let attempt = receipt.attempt.clone();
                            let Some(out) = receipt.settle(db, &req, &active)? else {
                                return Ok(None);
                            };
                            execution::finish_attempt(
                                db,
                                &req,
                                &active,
                                &attempt,
                                if out.failed { "failed" } else { "succeeded" },
                                None,
                                None,
                            )?;
                            Ok(Some(out))
                        })
                        .await?;
                    let Some(out) = recorded else {
                        return Ok(Progress::Pending);
                    };
                    if out.failed {
                        return Ok(Progress::Skip(out));
                    }
                    next
                }
            };
            request.arguments["url"] = json!(location);
        }
        Ok(Progress::Skip(Observation::error(
            &name,
            "The redirect chain exceeded the configured limit.",
        )))
    }
}
