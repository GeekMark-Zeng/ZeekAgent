//! Direct calls share exactly the same protocol negotiation. A named schema
//! tool only encodes a return value. It can never reach the tool executor.
use crate::{Error, Result};
use serde_json::Value;
use zeekagent_models::{
    Binding, Completion, Message, ModelRequest, ModelResponse, OutputFormat, Parameter, ToolChoice,
    ToolDefinition,
};

fn invalid() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "The model returned an invalid structured response.",
    )
}
pub(crate) fn decode(
    name: &str,
    response: &ModelResponse,
    request: &ModelRequest,
) -> Result<Value> {
    let Completion::Completed { tool_calls } = &response.completion else {
        return Err(invalid());
    };
    let document = match &tool_calls[..] {
        [tool] if !request.tools.is_empty() && tool.name == name => {
            Value::Object(tool.arguments.clone())
        }
        [] if !matches!(request.tool_choice, ToolChoice::Named(_)) => {
            zeekagent_domain::strict_json(response.text.trim()).map_err(|_| invalid())?
        }
        _ => return Err(invalid()),
    };
    Ok(document)
}

pub(crate) fn template(
    model: &Binding,
    name: &str,
    instruction: &str,
    schema: Value,
) -> Result<ModelRequest> {
    let profile = model.model().ok_or_else(invalid)?;
    let route = model.definition().route();
    let mut request = ModelRequest::chat(vec![Message::System(instruction.into())]);
    let doc = schema.as_object().ok_or_else(invalid)?.clone();
    if profile.structured_output && route.accepts_explicit_schema() {
        request.output = OutputFormat::Schema {
            name: name.into(),
            schema: doc,
            strict: Parameter::Omitted,
        };
    } else if profile.tool_calling {
        request.tools.push(ToolDefinition {
            name: name.into(),
            description: "Return the requested structured document.".into(),
            parameters: doc,
            strict: Parameter::Omitted,
        });
        if route.forced_tools {
            request.tool_choice = ToolChoice::Named(name.into());
        }
    }
    Ok(request)
}
