use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::BTreeSet;
use zeekagent_context::State;
use zeekagent_model_api::{Completion, ModelResponse, ToolCall};

pub const FORMAT: &str = "zeekagent.runtime.v1";

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Step {
    Model,
    Tools,
    AwaitAnswer,
    Review,
    Complete,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Cursor {
    format: String,
    run: String,
    generation: i64,
    actor: String,
    cycle: u64,
    step: Step,
    expected: Vec<String>,
    tool_index: u32,
    pub context: State,
    pub loaded: BTreeSet<String>,
    pub formal: bool,
    pub delivery: Option<String>,
    pub edited: bool,
    pub observed: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub repair: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reviewed: Option<String>,
    // A repeated failure cannot silently be reinterpreted as success.
    last_failure: Option<String>,
    repeated: u8,
}

#[derive(Debug, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("The execution cursor does not belong to this worker.")]
    Identity,
    #[error("Invalid or corrupt runtime checkpoint.")]
    Invalid,
    #[error("The model did not complete a response.")]
    Incomplete,
    #[error("The next tool does not match the validated proposal.")]
    Proposal,
}

#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub enum Transition {
    Continue,
    NeedsInput,
    RepeatedFailure,
}

fn signature(tool: &ToolCall) -> Result<String, Error> {
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &(&tool.call_id, &tool.name, &tool.arguments))
        .map_err(|_| Error::Invalid)?;
    Ok(format!("{:x}", hash.finalize()))
}

impl Cursor {
    pub fn start(run: &str, generation: i64, actor: &str, formal: bool) -> Result<Self, Error> {
        if run.trim().is_empty() || actor.trim().is_empty() || generation <= 0 {
            return Err(Error::Identity);
        }
        Ok(Self {
            format: FORMAT.into(),
            run: run.into(),
            generation,
            actor: actor.into(),
            cycle: 0,
            step: Step::Model,
            expected: vec![],
            tool_index: 0,
            context: State::default(),
            loaded: Default::default(),
            formal,
            delivery: None,
            edited: false,
            observed: false,
            repair: None,
            reviewed: None,
            last_failure: None,
            repeated: 0,
        })
    }
    pub fn resume(value: Value, run: &str, generation: i64, actor: &str) -> Result<Self, Error> {
        let data: Self = serde_json::from_value(value).map_err(|_| Error::Invalid)?;
        if data.run != run
            || data.generation != generation
            || data.actor != actor
            || data.format != FORMAT
        {
            return Err(Error::Identity);
        }
        if data.expected.is_empty() == matches!(data.step, Step::Tools | Step::AwaitAnswer)
            || (matches!(data.step, Step::Complete | Step::Review) != data.delivery.is_some())
        {
            return Err(Error::Invalid);
        }
        Ok(data)
    }
    pub fn checkpoint(&self) -> Result<Value, Error> {
        serde_json::to_value(self).map_err(|_| Error::Invalid)
    }
    pub fn step(&self) -> Step {
        self.step
    }
    pub fn require_review(&mut self) {
        self.formal = true;
        if self.step == Step::Complete {
            self.step = Step::Review;
        }
    }
    pub fn cycle(&self) -> u64 {
        self.cycle
    }
    pub fn actor(&self) -> &str {
        &self.actor
    }
    pub fn model_key(&self) -> String {
        format!("model/{}/{}/{}", self.generation, self.actor, self.cycle)
    }
    pub fn tool_key(&self) -> String {
        format!(
            "tool/{}/{}/{}/{}",
            self.generation, self.actor, self.cycle, self.tool_index
        )
    }
    pub fn calls_remaining(&self) -> usize {
        self.expected.len()
    }
    pub fn accepted(&mut self, answer: &ModelResponse, message_id: &str) -> Result<(), Error> {
        if self.step != Step::Model || message_id.is_empty() {
            return Err(Error::Invalid);
        }
        let Completion::Completed { tool_calls } = &answer.completion else {
            return Err(Error::Incomplete);
        };
        let mut seen = BTreeSet::new();
        if tool_calls
            .iter()
            .any(|t| t.call_id.is_empty() || !seen.insert(&t.call_id))
        {
            return Err(Error::Proposal);
        }
        let pending = tool_calls
            .iter()
            .map(signature)
            .collect::<Result<Vec<_>, _>>()?;
        self.cycle = self.cycle.checked_add(1).ok_or(Error::Invalid)?;
        self.tool_index = 0;
        self.expected = pending;
        self.step = if tool_calls.is_empty() {
            self.delivery = Some(message_id.to_string());
            if self.formal || self.edited || self.observed {
                Step::Review
            } else {
                Step::Complete
            }
        } else {
            Step::Tools
        };
        Ok(())
    }

    pub fn verify(&self, call: &ToolCall) -> Result<(), Error> {
        if !matches!(self.step, Step::Tools | Step::AwaitAnswer)
            || self.expected.first() != Some(&signature(call)?)
        {
            return Err(Error::Proposal);
        }
        Ok(())
    }
    pub fn wait_for_user(&mut self, call: &ToolCall) -> Result<Transition, Error> {
        self.verify(call)?;
        if self.step != Step::Tools || call.name != "ask_user" || self.expected.len() != 1 {
            return Err(Error::Proposal);
        }
        self.step = Step::AwaitAnswer;
        Ok(Transition::NeedsInput)
    }
    /// Call only after a trusted settlement. The model cannot supply its own
    /// effect category or the identity of the persisted result.
    pub fn settled(
        &mut self,
        call: &ToolCall,
        canonical: &str,
        failed: bool,
        result_digest: &str,
    ) -> Result<Transition, Error> {
        self.verify(call)?;
        if result_digest.is_empty() {
            return Err(Error::Invalid);
        }
        // Non-zero exit does not roll back earlier changes. A failed check
        // belongs to the review history just as much as a successful one.
        self.edited |= matches!(
            canonical,
            "write_file" | "edit_file" | "delete_file" | "run_shell"
        );
        self.observed |= matches!(
            canonical,
            "run_validation" | "run_browser" | "submit_verification"
        );
        self.expected.remove(0);
        self.tool_index = self.tool_index.checked_add(1).ok_or(Error::Invalid)?;
        self.step = if self.expected.is_empty() {
            Step::Model
        } else {
            Step::Tools
        };
        if failed {
            let mut hash = Sha256::new();
            serde_json::to_writer(&mut hash, &(canonical, &call.arguments, result_digest))
                .map_err(|_| Error::Invalid)?;
            let reference = format!("{:x}", hash.finalize());
            if self.last_failure.as_deref() == Some(&reference) {
                self.repeated = self.repeated.saturating_add(1);
            } else {
                self.last_failure = Some(reference);
                self.repeated = 1;
            }
            if self.repeated >= 3 && self.expected.is_empty() {
                return Ok(Transition::RepeatedFailure);
            }
        } else {
            self.last_failure = None;
            self.repeated = 0;
        }
        Ok(Transition::Continue)
    }
    pub fn input_changed(&mut self) -> Result<(), Error> {
        if !self.expected.is_empty() {
            return Err(Error::Invalid);
        }
        self.delivery = None;
        self.reviewed = None;
        self.repair = None;
        self.step = Step::Model;
        self.last_failure = None;
        self.repeated = 0;
        Ok(())
    }
}
