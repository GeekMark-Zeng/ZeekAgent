use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_context::State;
use zeekagent_model_api::{Completion, ModelResponse, ToolCall};
use zeekagent_verification::{ReadinessEntry, ReadinessGap};

pub const FORMAT: &str = "zeekagent.runtime.v1";

/// Bound by the host from the validated configuration, never from model input.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum ReviewPolicy {
    Adaptive,
    Required,
    SelfDirected,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Step {
    Model,
    Tools,
    AwaitAnswer,
    Review,
    Complete,
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Readiness {
    Pending,
    PendingCliRetries,
    PendingBoth,
    PendingDistinct {
        transition: bool,
        cli_retries: bool,
    },
    PendingExecution {
        transition: bool,
        cli_retries: bool,
        distinct: bool,
        measurement: bool,
        boundaries: bool,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        restart: bool,
    },
    Sent,
}

const TRANSITION_HINT: &str = concat!(
    "Before review, no current named test was recognized with both a rejection and a later check. ",
    "Reuse equivalent current evidence if available. For an actual gap, check preserved state, ",
    "the next valid operation and reopening where applicable. Stay within the assignment. ",
    "Do not repeat passing checks. This is a reminder, not an acceptance result."
);

const CLI_RESTART_HINT: &str = concat!(
    "No current named test binds two launches of the CLI to a restart check. ",
    "Use the current executable and an absolute entry path for both launches in one test. ",
    "Check the state after reopening and rerun only the affected test suite, not the benchmark."
);

const CLI_RETRY_HINT: &str = concat!(
    "Current receipts lack two distinct named tests that each launch the real CLI at least twice. ",
    "Check same-key retries after success and after a completed business refusal, using matching and conflicting inputs. ",
    "Use the current executable with an absolute path to the entry and named test output. ",
    "Verify the decision and absence of new effects. Reuse current evidence. Within scope, run only missing checks. ",
    "Do not rerun unchanged benchmarks or passing tests."
);

const DISTINCT_HINT: &str = concat!(
    "The frozen suite exposes fewer distinct named checks than the required review dimensions. ",
    "One large test or a rerun counts once. Keep passing checks intact. ",
    "For Node, register literal test names with node:test and use node --test <file>. ",
    "Self-printed PASS labels and inline probes cannot supply named assertions. ",
    "Add separate named tests for unproven behaviors through the real interface. Cover input types, ",
    "valid and invalid boundaries, identity and relationships where applicable, a dependent operation, ",
    "and a rejection followed by a successful change and reopen. ",
    "Run only affected tests. Do not repeat unchanged benchmarks."
);

const MEASUREMENT_HINT: &str = concat!(
    "The standalone Node measurement has a timing receipt but no named check in that script. ",
    "If required for delivery, bind the actual measured workload to a literal node:test case with assertions ",
    "for counts and result integrity. Preserve the requested entry point. Run the new case with node --test <file>. ",
    "Do not rerun an unchanged benchmark. For CLI data requirements also confirm that two named tests ",
    "exercise accepted and rejected values through the real command."
);

const BOUNDARY_HINT: &str = concat!(
    "The data checks lack two distinct named tests with verified CLI launches. ",
    "Use the current executable and an absolute entry path. Assert a valid boundary and an invalid value ",
    "of the correct type, checking the resulting state. Run only missing tests."
);

impl Readiness {
    fn hint(self) -> Option<&'static str> {
        let flags = match self {
            Self::Pending => return Some(TRANSITION_HINT),
            Self::PendingCliRetries => return Some(CLI_RETRY_HINT),
            Self::PendingBoth => [false, true, true, false, false, false],
            Self::PendingDistinct {
                transition,
                cli_retries,
            } => [true, transition, cli_retries, false, false, false],
            Self::PendingExecution {
                transition,
                cli_retries,
                distinct,
                measurement,
                boundaries,
                restart,
            } => [
                distinct,
                transition,
                cli_retries,
                measurement,
                boundaries,
                restart,
            ],
            Self::Sent => return None,
        };
        // Cache only the combinations actually used. No user text enters the checkpoint or cache.
        const HINTS: [&str; 6] = [
            DISTINCT_HINT,
            TRANSITION_HINT,
            CLI_RETRY_HINT,
            MEASUREMENT_HINT,
            BOUNDARY_HINT,
            CLI_RESTART_HINT,
        ];
        static CACHE: [std::sync::OnceLock<String>; 1 << HINTS.len()] =
            [const { std::sync::OnceLock::new() }; 1 << HINTS.len()];
        let key = flags
            .iter()
            .fold(0usize, |k, on| (k << 1) | usize::from(*on));
        if key == 0 {
            return None;
        }
        Some(CACHE[key].get_or_init(|| {
            HINTS
                .into_iter()
                .zip(flags)
                .filter_map(|(text, on)| on.then_some(text))
                .collect::<Vec<_>>()
                .join(" ")
        }))
    }
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Cursor {
    format: String,
    pub(crate) run: String,
    pub(crate) generation: i64,
    pub(crate) actor: String,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub(crate) selections: BTreeMap<String, crate::shortcuts::Binding>,
    cycle: u64,
    step: Step,
    pub(crate) expected: Vec<String>,
    tool_index: u32,
    pub context: State,
    pub loaded: BTreeSet<String>,
    #[serde(default, skip_serializing_if = "BTreeSet::is_empty")]
    queued_tools: BTreeSet<String>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    idle_tools: BTreeMap<String, u8>,
    // Only the execution host can enable this from the frozen configuration.
    // A checkpoint or a model reply can never waive verification.
    #[serde(skip)]
    self_checks: bool,
    pub formal: bool,
    pub delivery: Option<String>,
    pub edited: bool,
    pub observed: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub repair: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reviewed: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    readiness: Option<Readiness>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    readiness_entry: Option<ReadinessEntry>,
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

pub(crate) fn signature(tool: &ToolCall) -> Result<String, Error> {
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
            selections: Default::default(),
            tool_index: 0,
            context: State::default(),
            loaded: Default::default(),
            queued_tools: Default::default(),
            idle_tools: Default::default(),
            self_checks: false,
            formal,
            delivery: None,
            edited: false,
            observed: false,
            repair: None,
            reviewed: None,
            readiness: None,
            readiness_entry: None,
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
        if !data.valid_bindings()
            || data.test_supplement().is_some_and(|_| {
                !data.formal || data.reviewed.is_none() || data.supplement_target().is_err()
            })
            || data
                .readiness_entry
                .as_ref()
                .is_some_and(|entry| !entry.valid() || !data.formal || data.readiness.is_none())
            || matches!(
                data.readiness,
                Some(
                    Readiness::PendingExecution {
                        measurement: false,
                        boundaries: false,
                        restart: false,
                        ..
                    } | Readiness::PendingExecution {
                        cli_retries: true,
                        restart: true,
                        ..
                    }
                )
            )
            || data.transition_hint().is_some() && (data.step != Step::Model || !data.formal)
            || data.expected.is_empty() == matches!(data.step, Step::Tools | Step::AwaitAnswer)
            || (matches!(data.step, Step::Complete | Step::Review) != data.delivery.is_some())
        {
            return Err(Error::Invalid);
        }
        Ok(data)
    }
    pub fn checkpoint(&self) -> Result<Value, Error> {
        serde_json::to_value(self).map_err(|_| Error::Invalid)
    }

    /// Construct a fresh native cursor after offline verification of one
    /// historical boundary. Never import a provider continuation, cached
    /// permission, claimed operation or unverified acceptance decision.
    pub fn handoff(
        run: &str,
        generation: i64,
        actor: &str,
        completed_models: u64,
        pending: Option<&ToolCall>,
        waiting_for_answer: bool,
        requires_review: bool,
    ) -> Result<Self, Error> {
        let mut data = Self::start(run, generation, actor, requires_review)?;
        data.cycle = completed_models;
        if let Some(call) = pending {
            if completed_models == 0
                || call.call_id.trim().is_empty()
                || call.name.trim().is_empty()
                || waiting_for_answer != (call.name == "ask_user")
            {
                return Err(Error::Proposal);
            }
            data.expected.push(signature(call)?);
            data.step = Step::Tools;
            if waiting_for_answer {
                data.wait_for_user(call)?;
            }
        } else if waiting_for_answer {
            return Err(Error::Proposal);
        }
        Ok(data)
    }

    /// Replaying a reviewed historical boundary reprojects its public
    /// messages. The new actor never inherits pending calls, an approval,
    /// private provider continuation state or the old delivery verdict.
    pub fn replay(
        source: &Value,
        run: &str,
        generation: i64,
        actor: &str,
        policy: ReviewPolicy,
    ) -> Result<Self, Error> {
        let previous = source["run_id"]
            .as_str()
            .filter(|id| !id.is_empty() && *id != run)
            .ok_or(Error::Identity)?;
        let original = source["generation"]
            .as_i64()
            .filter(|g| *g > 0)
            .ok_or(Error::Identity)?;
        let prior = &source["state"];
        let review = match source["format"].as_str() {
            Some("zeekagent.checkpoint.v1") => {
                let owner = prior["actor"]
                    .as_str()
                    .filter(|id| !id.is_empty() && *id != actor)
                    .ok_or(Error::Identity)?;
                let old = Self::resume(prior.clone(), previous, original, owner)?;
                old.formal
                    || (policy != ReviewPolicy::SelfDirected && (old.edited || old.observed))
                    || old.repair.is_some()
                    || old.reviewed.is_some()
            }
            Some("zeekagent.legacy.checkpoint.v1")
                if source["source_digest"]
                    .as_str()
                    .is_some_and(|d| d.len() == 64 && d.bytes().all(|c| c.is_ascii_hexdigit()))
                    && prior["next"].is_string() =>
            {
                true
            }
            _ => return Err(Error::Invalid),
        };
        Self::start(
            run,
            generation,
            actor,
            policy == ReviewPolicy::Required || review,
        )
    }
    pub(crate) fn self_checks_enabled(&self) -> bool {
        self.self_checks && !self.formal
    }

    pub fn use_self_checks(&mut self) -> Result<(), Error> {
        if self.formal
            || self.step == Step::Review
            || self.repair.is_some()
            || self.reviewed.is_some()
            || self.readiness.is_some()
        {
            return Err(Error::Invalid);
        }
        self.self_checks = true;
        Ok(())
    }

    pub fn step(&self) -> Step {
        self.step
    }
    pub fn readiness_available(&self) -> bool {
        self.readiness.is_none() && self.reviewed.is_none() && self.repair.is_none()
    }

    pub fn readiness_entry(&self) -> Option<&ReadinessEntry> {
        self.readiness_entry.as_ref()
    }

    pub fn note_transition_gap(
        &mut self,
        proposal: Option<&ToolCall>,
    ) -> Result<&'static str, Error> {
        self.note_readiness_gap(ReadinessGap::Transition, proposal)
    }

    /// Leave counters, limits and all evidence untouched. A submitted tool
    /// receives the notice in its result. A text delivery needs a single
    /// runtime message on the next normal developer request.
    pub fn note_readiness_gap(
        &mut self,
        gap: ReadinessGap,
        proposal: Option<&ToolCall>,
    ) -> Result<&'static str, Error> {
        self.return_for_checks(gap, proposal, None)
    }

    pub fn return_for_checks(
        &mut self,
        gap: ReadinessGap,
        proposal: Option<&ToolCall>,
        entry: Option<ReadinessEntry>,
    ) -> Result<&'static str, Error> {
        if !self.readiness_available() || entry.as_ref().is_some_and(|e| !e.valid()) {
            return Err(Error::Invalid);
        }
        let pending = match gap {
            ReadinessGap::Transition => Readiness::Pending,
            ReadinessGap::CliRetries => Readiness::PendingCliRetries,
            ReadinessGap::Both => Readiness::PendingBoth,
            ReadinessGap::DistinctChecks {
                transition,
                cli_retries,
            } => Readiness::PendingDistinct {
                transition,
                cli_retries,
            },
            ReadinessGap::ExecutionChecks {
                transition,
                cli_retries,
                distinct,
                measurement,
                boundaries,
                restart,
            } => {
                if !(measurement || boundaries || restart) || restart && cli_retries {
                    return Err(Error::Invalid);
                }
                Readiness::PendingExecution {
                    transition,
                    cli_retries,
                    distinct,
                    measurement,
                    boundaries,
                    restart,
                }
            }
        };
        if let Some(tool) = proposal {
            self.verify(tool)?;
            if self.step != Step::Tools
                || self.expected.len() != 1
                || self.tool_index != 0
                || tool.name != "submit_verification"
            {
                return Err(Error::Proposal);
            }
            self.readiness = Some(Readiness::Sent);
        } else {
            if self.step != Step::Review || self.delivery.take().is_none() {
                return Err(Error::Invalid);
            }
            self.readiness = Some(pending);
            self.step = Step::Model;
        }
        self.readiness_entry = entry;
        self.require_review();
        pending.hint().ok_or(Error::Invalid)
    }

    pub(crate) fn transition_hint(&self) -> Option<&'static str> {
        self.readiness.and_then(Readiness::hint)
    }

    fn consume_hint(&mut self) {
        if self.transition_hint().is_some() {
            self.readiness = Some(Readiness::Sent);
        }
    }
    pub fn require_review(&mut self) {
        self.formal = true;
        if self.step == Step::Complete {
            self.step = Step::Review;
        }
    }
    /// A checkout or recursive operation can have a real file delta even
    /// when the tool failed. Only the host's durable change set counts.
    pub fn observe_changes(&mut self, changed_files: u64) {
        if changed_files > 0 {
            self.edited = true;
            if !self.self_checks && self.step == Step::Complete {
                self.step = Step::Review;
            }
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
    /// Consume only the request identity of a confirmed provider rejection.
    /// The caller proves the receipt, journal and explicit user continuation.
    /// This is not a model response: retain the review, context and pending hints.
    pub fn skip_rejected_request(&mut self, key: &str) -> Result<(), Error> {
        if self.step != Step::Model || !self.expected.is_empty() || key != self.model_key() {
            return Err(Error::Invalid);
        }
        self.cycle = self.cycle.checked_add(1).ok_or(Error::Invalid)?;
        Ok(())
    }
    pub fn tool_key(&self) -> String {
        format!(
            "tool/{}/{}/{}/{}",
            self.generation, self.actor, self.cycle, self.tool_index
        )
    }
    /// Resolve a discovery only after its entire proposal batch has settled.
    /// The next offer is always intersected with live permissions.
    pub fn load_next(&mut self, name: String) {
        self.queued_tools.insert(name);
    }

    fn finish_selection(&mut self, canonical: &str) {
        if self.loaded.contains(canonical) {
            self.queued_tools.insert(canonical.into());
        }
        if !self.expected.is_empty() {
            return;
        }
        // Short bursts of related operations share a stable schema. Process
        // controls remain accessible for as long as their owner can act.
        self.loaded.retain(|name| {
            if self.queued_tools.contains(name)
                || matches!(name.as_str(), "get_process" | "stop_process")
            {
                self.idle_tools.remove(name);
                return true;
            }
            let count = self.idle_tools.entry(name.clone()).or_default();
            *count = count.saturating_add(1);
            *count < 3
        });
        self.idle_tools.retain(|k, _| self.loaded.contains(k));
        self.loaded.append(&mut self.queued_tools);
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
        self.consume_hint();
        self.tool_index = 0;
        self.expected = pending;
        self.selections.clear();
        self.step = if tool_calls.is_empty() {
            self.delivery = Some(message_id.to_string());
            if self.formal || !self.self_checks && (self.edited || self.observed) {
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
            || self.expected.first() != Some(&self.bound_signature(signature(call)?))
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
        self.finish_selection(canonical);
        if !self.selections.is_empty() {
            self.selections.remove(&signature(call)?);
        }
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
        self.readiness_entry = None;
        self.consume_hint();
        self.reviewed = None;
        self.repair = None;
        self.step = Step::Model;
        self.last_failure = None;
        self.repeated = 0;
        Ok(())
    }
}
