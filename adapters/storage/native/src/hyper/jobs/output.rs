//! Coordinator output contracts are return channels only. A tool response
//! never reaches the workspace tool dispatcher or grants permission to act.
use super::*;
use crate::inference::direct::document;
use zeekagent_models::{Completion, ModelResponse, ToolChoice};

pub(super) enum Contract {
    Conversation { selected: bool },
    Current,
    History,
    Advice,
    Decision { owners: bool, dependencies: bool },
    Synthesis,
    Verification,
}

const CONVERSATION: &str = "ConversationDecision";

impl Contract {
    pub(super) fn negotiate(self, model: &Binding, request: &mut ModelRequest) -> Result<()> {
        let (name, schema) = match self {
            Self::Current => ("CurrentPlan", plan(false)?),
            Self::History => ("HistoryPlan", plan(true)?),
            Self::Conversation { selected } => (CONVERSATION, decision(selected)?),
            Self::Advice => ("HyperReviewAdvice", component("HyperReviewAdvice")?),
            Self::Decision {
                owners,
                dependencies,
            } => ("HyperDecisionReview", options(owners, dependencies)?),
            Self::Synthesis => ("HyperSynthesisAdvice", synthesis()?),
            Self::Verification => ("SynthesisReview", review()),
        };
        let channel = document::template(model, name, "", schema)?;
        request.output = channel.output;
        request.tools = channel.tools;
        request.tool_choice = channel.tool_choice;
        if !request.tools.is_empty()
            && let Some(Message::System(instructions)) = request.messages.first_mut()
        {
            instructions.push_str(&format!(
                " Return this JSON as the arguments of {name} once. This is a result format, not an action."
            ));
        }
        Ok(())
    }
}

fn options(owners: bool, dependencies: bool) -> Result<Value> {
    let mut contract = component("HyperReviewAdvice")?;
    let key = json!({"type":"string","minLength":1});
    let citation = json!({"type":"integer","minimum":1});
    if owners {
        contract["properties"]["assignments"] = json!({"type":"array","items":{
            "type":"object","additionalProperties":false,
            "required":["requirement_id","owner_task_id","participant_task_ids","source_number"],
            "properties":{"requirement_id":key,"owner_task_id":key,"source_number":citation,
                "participant_task_ids":{"type":"array","minItems":2,"items":key}}
        }});
    }
    if dependencies {
        contract["properties"]["dependency_changes"] = json!({"type":"array","items":{
            "type":"object","additionalProperties":false,"required":["option_id","source_number"],
            "properties":{"option_id":key,"source_number":citation}
        }});
    }
    Ok(contract)
}

// Only inline closed leaf contracts. Avoid unsupported external references and
// do not expose fields belonging to a published, versioned receipt.
fn component(name: &'static str) -> Result<Value> {
    let mut contract = crate::configuration::api_schema(name)?;
    let components = contract["components"]["schemas"]
        .as_object_mut()
        .filter(|definitions| definitions.len() == 1)
        .ok_or_else(Error::unavailable)?;
    components.remove(name).ok_or_else(Error::unavailable)
}

fn plan(history: bool) -> Result<Value> {
    let mut source = component("HyperSourceAssignment")?;
    source["required"] = json!(["quote", "owner_index", "participant_indices"]);
    if history {
        source["properties"]["input_revision"] = json!({
            "anyOf":[{"type":"integer","minimum":1},{"type":"null"}],
            "description":"Only disambiguate a quote repeated in different inputs."
        });
    } else {
        source["properties"]
            .as_object_mut()
            .ok_or_else(Error::unavailable)?
            .remove("input_revision");
    }
    Ok(json!({
        "type":"object","additionalProperties":false,
        "properties":{
            "summary":{"type":"string","minLength":1},
            "proposals":{"type":"array","minItems":1,"items":component("HyperProposal")?},
            "dependencies":{"type":"array","items":component("HyperPlanDependency")?},
            "source_assignments":{"anyOf":[{"type":"array","items":source},{"type":"null"}]}
        },
        "required":["summary","proposals","dependencies"]
    }))
}

fn decision(selected: bool) -> Result<Value> {
    let destinations: &[&str] = if selected {
        &["new", "current"]
    } else {
        &["new"]
    };
    Ok(json!({
        "type":"object","additionalProperties":false,"required":["decision"],
        "properties":{"decision":{"anyOf":[
            {"type":"object","additionalProperties":false,"required":["kind","text"],"properties":{
                "kind":{"type":"string","enum":["reply","clarify"]},"text":{"type":"string","minLength":1}
            }},
            {"type":"object","additionalProperties":false,"required":["kind","authorization","plan"],"properties":{
                "kind":{"type":"string","enum":["delegate"]},"authorization":{"type":"string","minLength":1},
                "destination":{"anyOf":[{"type":"string","enum":destinations},{"type":"null"}]},
                "plan":plan(false)?
            }}
        ]}}
    }))
}

fn citations() -> Value {
    json!({"type":"array","minItems":1,"items":{
        "type":"object","additionalProperties":false,"required":["source_number","passage_number"],
        "properties":{"source_number":{"type":"integer","minimum":1},"passage_number":{"type":"integer","minimum":1}}
    }})
}

fn synthesis() -> Result<Value> {
    let mut advice = component("HyperReviewAdvice")?;
    advice["required"] = json!([
        "summary",
        "next_steps",
        "source_numbers",
        "status",
        "citations"
    ]);
    advice["properties"]["status"] =
        json!({"type":"string","enum":["answered","insufficient_evidence"]});
    advice["properties"]["citations"] = citations();
    Ok(advice)
}

fn review() -> Value {
    json!({
        "type":"object","additionalProperties":false,"required":["supported","assessment"],
        "properties":{
            "supported":{"type":"boolean"},"assessment":{"type":"string","minLength":1},
            "support":{"type":"array","items":{
                "type":"object","additionalProperties":false,"required":["claim_number","citations"],
                "properties":{"claim_number":{"type":"integer","minimum":1},"citations":citations()}
            }},
            "issue":{"anyOf":[{"type":"null"},{"type":"string","enum":[
                "incorrect_fact","missing_requirement","citation_mismatch","execution_scope","unsupported_action"
            ]}]}
        }
    })
}

pub(crate) enum Output {
    Document(String),
    MissingPlan(Value),
    Rejected,
}

pub(crate) fn decode(
    db: &Connection,
    job: &JobLease,
    request: &ModelRequest,
    response: &ModelResponse,
    correction: Option<&Value>,
) -> Output {
    let Completion::Completed { tool_calls } = &response.completion else {
        return Output::Rejected;
    };
    if tool_calls.is_empty()
        && correction.is_none()
        && !matches!(request.tool_choice, ToolChoice::Named(_))
    {
        // Preserve the existing strict JSON and domain error handling in publish().
        return Output::Document(response.text.clone());
    }
    let [channel] = request.tools.as_slice() else {
        return Output::Rejected;
    };
    let Ok(raw) = document::decode(&channel.name, response, request) else {
        return Output::Rejected;
    };
    if let Some(expected) = correction {
        let mut retained = raw.clone();
        let plan = retained
            .get_mut("decision")
            .and_then(Value::as_object_mut)
            .and_then(|d| d.remove("plan"));
        if tool_calls.len() != 1 || !plan.is_some_and(|p| p.is_object()) || retained != *expected {
            return Output::Rejected;
        }
    } else if channel.name == CONVERSATION
        && response.text.trim().is_empty()
        && missing_plan(db, job, &raw)
    {
        return Output::MissingPlan(raw);
    }
    Output::Document(raw.to_string())
}

fn missing_plan(db: &Connection, job: &JobLease, raw: &Value) -> bool {
    let Some(decision) = raw["decision"].as_object() else {
        return false;
    };
    if job.kind != "hyper_conversation"
        || raw.as_object().is_none_or(|map| map.len() != 1)
        || raw["decision"]["kind"] != "delegate"
        || !decision
            .keys()
            .all(|key| matches!(key.as_str(), "kind" | "authorization" | "destination"))
    {
        return false;
    }
    let Some(quote) = raw["decision"]["authorization"].as_str() else {
        return false;
    };
    let Ok(destination) = serde_json::from_value(raw["decision"]["destination"].clone()) else {
        return false;
    };
    let Ok(turn) = current_turn(db, job) else {
        return false;
    };
    turn["text"].as_str().is_some_and(|text| {
        conversation::authorized_destination(
            text,
            job.payload["objective_id"].is_string(),
            quote,
            destination,
        )
        .is_ok()
    })
}
