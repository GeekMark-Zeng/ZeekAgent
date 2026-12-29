use super::Cursor;
use std::collections::BTreeSet;
use zeekagent_context::{Error, Projection, View, Window, estimate};
use zeekagent_model_api::{Message, ModelProfile, ModelRequest};
use zeekagent_tools::Surface;

/// These properties come from the current lease and tool registry. No
/// checkpoint restores a permission or activates an unavailable executor.
#[derive(Default)]
pub struct Access {
    pub single: bool,
    /// Frozen opt-outs for a development. They can hide features, never grant tools.
    pub disabled: BTreeSet<String>,
    pub workspace: bool,
    pub external_reads: bool,
    pub can_write: bool,
    pub validation: bool,
    pub python: bool,
    pub command: bool,
    pub local_programs: Option<zeekagent_tools::LocalPrograms>,
    pub tool_timeout_seconds: Option<u64>,
    pub container: bool,
    pub browser: bool,
    pub artifact: bool,
    pub web: bool,
    pub search: bool,
    pub git: bool,
    pub worktree: bool,
    pub coordinator: bool,
    pub handoffs: bool,
    pub memory: bool,
    pub skills: bool,
    pub review: bool,
    pub delegate: bool,
    pub child_work: bool,
    pub extension_tools: zeekagent_tools::Extensions,
    pub allowed_tools: Option<BTreeSet<String>>,
}

impl Access {
    pub fn tools(&self, cursor: &Cursor) -> Surface {
        let mut available: BTreeSet<String> = ["search_tools", "ask_user", "manage_context"]
            .into_iter()
            .map(String::from)
            .collect();
        if self.disabled.contains("working_context") {
            available.remove("manage_context");
        }
        if self.workspace || self.external_reads {
            available.extend(
                zeekagent_tools::FILE_READS
                    .iter()
                    .copied()
                    .map(String::from),
            );
        }
        if self.workspace {
            if self.git {
                available.extend(zeekagent_tools::GIT_READS.iter().copied().map(String::from));
                if self.worktree && self.can_write {
                    available.extend(
                        zeekagent_tools::GIT_PROPOSALS
                            .iter()
                            .copied()
                            .map(String::from),
                    );
                }
            }
            available.extend(
                ["get_process", "stop_process"]
                    .into_iter()
                    .map(String::from),
            );
            if self.can_write {
                available.extend(
                    ["write_file", "edit_file", "delete_file", "delete_directory"]
                        .into_iter()
                        .map(String::from),
                );
            }
        }
        for (enabled, name) in [
            (self.workspace && self.validation, "run_validation"),
            (
                self.workspace && self.can_write && self.command,
                "run_shell",
            ),
            (self.workspace && self.browser, "run_browser"),
            (self.artifact, "read_artifact"),
            (self.web, "web_fetch"),
            (self.web && self.search, "web_search"),
            (self.coordinator, "report_to_coordinator"),
            (self.coordinator && self.handoffs, "list_handoffs"),
            (self.coordinator && self.handoffs, "read_handoff"),
            (self.memory, "remember_memory"),
            (self.skills, "use_skill"),
            (self.review, "submit_verification"),
        ] {
            if enabled {
                available.insert(name.into());
            }
        }
        if !self.single && self.delegate {
            available.extend(
                zeekagent_tools::COORDINATION
                    .iter()
                    .copied()
                    .map(String::from),
            );
            if self.workspace && self.can_write {
                available.extend(
                    zeekagent_tools::MODULE_TOOLS
                        .iter()
                        .copied()
                        .map(String::from),
                );
            }
        }
        if let Some(allowed) = &self.allowed_tools {
            available.retain(|name| allowed.contains(name));
        }
        if cursor.test_supplement().is_some() {
            available.retain(|name| super::shortcuts::supplement_tool(name));
            if self
                .local_programs
                .as_ref()
                .is_some_and(|local| local.programs.is_empty())
            {
                available.remove("run_validation");
            }
            if self.single
                || self.container
                || self.disabled.contains("automatic_evidence_binding")
                || !available.contains("run_validation")
            {
                available.remove("edit_file");
            }
            // Do not carry extensions, shell tools, aliases or cached selections
            // from general development into a single-file test supplement.
            return zeekagent_standard::surface(available, &cursor.loaded)
                .with_local_programs(self.local_programs.as_ref())
                .with_tool_timeout(self.tool_timeout_seconds)
                .all_authorized();
        }
        let selected;
        let selected = if self.coordinator && self.handoffs || self.child_work && !self.single {
            selected = cursor
                .loaded
                .iter()
                .cloned()
                .chain(
                    ["list_handoffs", "read_handoff"]
                        .map(String::from)
                        .into_iter()
                        .filter(|_| self.coordinator && self.handoffs),
                )
                .chain(
                    zeekagent_tools::COORDINATION
                        .iter()
                        .filter(|_| self.child_work && !self.single)
                        .map(|k| k.to_string()),
                )
                .collect();
            &selected
        } else {
            &cursor.loaded
        };
        let static_tools =
            self.disabled.contains("dynamic_tools") || !available.contains("search_tools");
        let surface = if self.single && !self.disabled.contains("simplified_execution") {
            zeekagent_minimal::surface(available, selected)
        } else {
            zeekagent_standard::surface(available, selected)
        }
        .with_container(self.container)
        .with_local_programs(self.local_programs.as_ref())
        .with_python(self.python)
        .with_tool_timeout(self.tool_timeout_seconds)
        .with_inspection_reports(!self.can_write)
        .with_automatic_binding(!self.disabled.contains("automatic_evidence_binding"))
        .with_extensions(&self.extension_tools, &cursor.loaded);
        let surface = if static_tools {
            surface.all_authorized()
        } else {
            surface
        };
        if !self.workspace && self.external_reads {
            surface.external_reads_only(&cursor.loaded)
        } else {
            surface
        }
    }
}

#[derive(Default)]
pub struct Intent {
    pub goal: bool,
    pub explicit_requirements: bool,
    pub managed: bool,
    pub verification_required: bool,
}
impl Intent {
    pub fn needs_verification(&self) -> bool {
        self.goal || self.explicit_requirements || self.managed || self.verification_required
    }
}

/// Separate trusted instructions from observations. A recalled note or a
/// finding can constrain neither permissions nor the task's source of truth.
#[derive(Default)]
pub struct Prompt {
    pub rules: Vec<String>,
    pub references: serde_json::Map<String, serde_json::Value>,
}

pub struct Input {
    pub working: zeekagent_context::WorkingStats,
    discover_context: bool,
    pub(crate) self_checks: bool,
    pub(crate) offer_scope: Option<String>,
    pub(crate) offers: crate::shortcuts::Offers,
    pub request: ModelRequest,
    pub source_ids: Vec<String>,
    pub omitted: Vec<String>,
    pub estimated_input: u64,
}

impl Input {
    /// Keep stable policy text and schemas first. Scope changes are reflected
    /// before every exchange. Tool argument history is never re-serialized as instructions.
    pub fn build(
        access: &Access,
        cursor: &Cursor,
        view: &View,
        model: &ModelProfile,
        prompt: &Prompt,
        automatic_compression: bool,
    ) -> Result<Self, Error> {
        let system = if access.single && !access.disabled.contains("compact_prompts") {
            zeekagent_minimal::SYSTEM
        } else {
            zeekagent_standard::SYSTEM
        };
        let mut request = ModelRequest::chat(vec![Message::System(system.into())]);
        request
            .messages
            .extend(prompt.rules.iter().cloned().map(Message::System));
        if !prompt.references.is_empty() {
            request.messages.push(Message::RuntimeContext(serde_json::json!({
                "kind":"reference_data","instructions":false,"grants":false,"items":prompt.references
            }).to_string()));
        }
        let mut fixed = request
            .messages
            .iter()
            .map(estimate)
            .fold(0u64, u64::saturating_add);
        let reminder = cursor
            .transition_hint()
            .map(|text| Message::RuntimeContext(text.into()));
        if let Some(note) = &reminder {
            fixed = fixed.saturating_add(estimate(note));
        }
        let mut offer_scope = None;
        let mut discover_context = false;
        if model.tool_calling {
            let surface = access.tools(cursor);
            if surface.local_selections() {
                offer_scope = Some(cursor.offer_scope());
            }
            discover_context = surface.discoverable("manage_context");
            request.tools = surface.offered();
            for tool in &request.tools {
                fixed = fixed.saturating_add(zeekagent_context::tool_cost(tool));
            }
        }
        let window = Window::for_model(model, fixed, automatic_compression)?;
        let Projection {
            stats,
            messages,
            source_ids,
            omitted,
            estimated_input,
        } = view.project(window)?;
        request.messages.extend(messages);
        request.messages.extend(reminder);
        Ok(Self {
            working: stats,
            discover_context,
            self_checks: access.single && access.can_write && cursor.self_checks_enabled(),
            offer_scope,
            offers: Default::default(),
            request,
            source_ids,
            omitted,
            estimated_input: fixed.saturating_add(estimated_input),
        })
    }
}

impl Input {
    /// Attach one observation to the outgoing request only. The stable prefix,
    /// saved conversation, model settings and tool-result pairs stay unchanged.
    pub fn feedback(&mut self, profile: &ModelProfile, calls: u64) {
        if calls == 0 || !matches!(self.request.messages.last(), Some(Message::Tool { .. })) {
            return;
        }
        let Some(limit) = profile.input_capacity(profile.max_output_tokens) else {
            return;
        };
        let used = self.estimated_input;
        let remaining = limit.saturating_sub(used);
        if remaining <= 512
            || !(calls.is_multiple_of(8)
                || calls.is_multiple_of(3) && used.saturating_mul(100) >= limit.saturating_mul(72))
        {
            return;
        }
        if self.working.reclaimable_tokens_estimate < 512 {
            return;
        }
        let control = if self
            .request
            .tools
            .iter()
            .any(|tool| tool.name == "manage_context")
        {
            "manage_context"
        } else if self.discover_context {
            "load manage_context via search_tools"
        } else {
            return;
        };
        let note = Message::RuntimeContext(format!(
            "[Context estimate {used}/{limit}. {} older groups (~{} tokens) can be released. Optional: {control}.]",
            self.working.reclaimable_sources, self.working.reclaimable_tokens_estimate
        ));
        let cost = estimate(&note);
        if cost <= remaining {
            self.estimated_input += cost;
            self.request.messages.push(note);
        }
    }
}
