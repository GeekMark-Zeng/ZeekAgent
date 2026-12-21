use serde::{Deserialize, Serialize};

/// Wire protocols are distinct from integration IDs. Some integrations implement two protocols.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq, PartialOrd, Ord, Hash)]
#[serde(rename_all = "snake_case")]
pub enum Protocol {
    OpenaiChat,
    OpenaiResponses,
    AnthropicMessages,
    GoogleGenai,
    OllamaChat,
    CohereChat,
    ContextualGenerate,
    RunpodJobs,
    KineticaSql,
    GoogleVertex,
    AnthropicVertex,
    BedrockConverse,
    WatsonxChat,
    OciChat,
    OciDeployment,
    AppleFoundation,
    KalibrRouter,
    Spendguard,
}

#[derive(Clone, Copy, Default, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum WindowKind {
    /// Input and maximum output share the context window.
    #[default]
    Shared,
    /// The provider advertises a separate input limit.
    Input,
}

#[derive(Clone, Copy, Default, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CapabilitySource {
    #[default]
    Declared,
    Discovered,
    Tested,
}

#[derive(Clone, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ModelProfile {
    pub name: String,
    pub context_window_tokens: u64,
    #[serde(default, skip_serializing_if = "is_shared")]
    pub context_window_kind: WindowKind,
    pub max_output_tokens: u64,
    pub vision: bool,
    pub tool_calling: bool,
    pub structured_output: bool,
    #[serde(default)]
    pub reasoning: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reasoning_effort: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub reasoning_effort_levels: Vec<String>,
    #[serde(default)]
    pub image_media_types: Vec<String>,
    #[serde(default)]
    pub capability_source: CapabilitySource,
}

fn is_shared(kind: &WindowKind) -> bool {
    *kind == WindowKind::Shared
}

fn valid_effort(effort: &str) -> bool {
    let mut bytes = effort.bytes();
    effort.len() <= 32
        && bytes.next().is_some_and(|x| x.is_ascii_lowercase())
        && bytes.all(|x| x.is_ascii_lowercase() || x.is_ascii_digit() || matches!(x, b'-' | b'_'))
}

impl ModelProfile {
    /// Validate a frozen profile without consulting vendor defaults or guessing missing capacities.
    pub fn is_valid(&self) -> bool {
        if self.name.trim().is_empty()
            || self.name.chars().any(char::is_control)
            || self.input_capacity(self.max_output_tokens).is_none()
        {
            return false;
        }
        let levels = &self.reasoning_effort_levels;
        if !self.reasoning && (!levels.is_empty() || self.reasoning_effort.is_some()) {
            return false;
        }
        let mut distinct = std::collections::HashSet::new();
        if !levels.iter().all(|v| valid_effort(v) && distinct.insert(v)) {
            return false;
        }
        self.reasoning_effort.as_ref().is_none_or(|value| {
            valid_effort(value) && (levels.is_empty() || levels.contains(value))
        })
    }

    pub fn input_capacity(&self, output: u64) -> Option<u64> {
        if output == 0 || output > self.max_output_tokens {
            return None;
        }
        let input = match self.context_window_kind {
            WindowKind::Shared => self.context_window_tokens.checked_sub(output)?,
            WindowKind::Input => self.context_window_tokens,
        };
        (input > 0).then_some(input)
    }
}
