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
    pub workspace: bool,
    pub can_write: bool,
    pub validation: bool,
    pub command: bool,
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
    pub extension_tools: zeekagent_tools::Extensions,
    pub allowed_tools: Option<BTreeSet<String>>,
}

impl Access {
    pub fn tools(&self, cursor: &Cursor) -> Surface {
        let mut available: BTreeSet<String> = ["search_tools", "ask_user", "manage_context"]
            .into_iter()
            .map(String::from)
            .collect();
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
                [
                    "list_directory",
                    "read_file",
                    "search_content",
                    "search_files",
                    "get_process",
                    "stop_process",
                ]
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
        let selected;
        let selected = if self.coordinator && self.handoffs {
            selected = cursor
                .loaded
                .iter()
                .cloned()
                .chain(["list_handoffs", "read_handoff"].map(String::from))
                .collect();
            &selected
        } else {
            &cursor.loaded
        };
        if self.single {
            zeekagent_minimal::surface(available, selected)
        } else {
            zeekagent_standard::surface(available, selected)
        }
        .with_extensions(&self.extension_tools, &cursor.loaded)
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

pub struct Input {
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
        required: &[String],
        automatic_compression: bool,
    ) -> Result<Self, Error> {
        let system = if access.single {
            zeekagent_minimal::SYSTEM
        } else {
            zeekagent_standard::SYSTEM
        };
        let mut request = ModelRequest::chat(vec![Message::System(system.into())]);
        request
            .messages
            .extend(required.iter().cloned().map(Message::System));
        let mut fixed = request
            .messages
            .iter()
            .map(estimate)
            .fold(0u64, u64::saturating_add);
        if model.tool_calling {
            request.tools = access.tools(cursor).offered();
            for tool in &request.tools {
                let schema = serde_json::to_vec(&tool.parameters).map_err(|_| Error::Invalid)?;
                let size = tool.name.len() + tool.description.len() + schema.len();
                fixed = fixed.saturating_add((size as u64).div_ceil(3) + 12);
            }
        }
        let window = Window::for_model(model, fixed, automatic_compression)?;
        let Projection {
            messages,
            source_ids,
            omitted,
            estimated_input,
        } = view.project(window)?;
        request.messages.extend(messages);
        Ok(Self {
            request,
            source_ids,
            omitted,
            estimated_input: fixed.saturating_add(estimated_input),
        })
    }
}
