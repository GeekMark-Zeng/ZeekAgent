//! Establish the independent expected result before the verifier receives a
//! test name, file body, execution receipt or earlier gap. This step has no
//! execution tools. The subsequent assessment still needs actual assertions.
use super::*;
use zeekagent_verification::Strategy;

const RECORD: &str = "record_expected_case";

fn question(plan: &zeekagent_verification::Plan) -> Option<prompt::Request> {
    if plan.strategy != Strategy::Goal
        || !plan.requires_process
        || !plan.observer.independent_of(&plan.developer)
    {
        return None;
    }
    let rule = plan
        .coverage
        .iter()
        .find(|row| row.id == "independent_composition")?;
    let contract = json!({
        "assignment": plan.passages.iter().map(|p| &p.text).collect::<Vec<_>>(),
        "requirement": rule.requirement,
    });
    let mut model = ModelRequest::chat(vec![
        Message::System(concat!(
            "Before inspection, specify one concrete black-box test from the public requirements. ",
            "Use record_expected_case once with the starting state, two or more interacting operations ",
            "and the exact observable result. Supply only the test data. No file access, tools or verdicts."
        ).into()),
        Message::user(contract.to_string()),
    ]);
    let field = json!({"type":"string","minLength":1,"maxLength":1024});
    model.tools.push(ToolDefinition {
        name: RECORD.into(),
        description: "Record the expected result before seeing implementation or test evidence.".into(),
        strict: Parameter::Omitted,
        parameters: json!({
            "type":"object", "additionalProperties":false, "required":["given","operations","expected"],
            "properties":{"given":field, "expected":field,
                "operations":{"type":"array","minItems":2,"maxItems":12,"items":field}}
        }).as_object().unwrap().clone(),
    });
    Some(prompt::Request {
        model,
        protocol: json!(["expected-case/1", digest(&contract)]),
        criteria: criteria::Criteria::default(),
    })
}

fn declaration(calls: &[ToolCall]) -> Option<Value> {
    let [call] = calls else { return None };
    if call.name != RECORD || call.arguments.len() != 3 {
        return None;
    }
    let valid = |value: &Value| {
        value
            .as_str()
            .is_some_and(|s| !s.trim().is_empty() && !s.contains('\0') && s.chars().count() <= 1024)
    };
    let args = &call.arguments;
    let operations = args.get("operations")?.as_array()?;
    if !valid(args.get("given")?)
        || !valid(args.get("expected")?)
        || !(2..=12).contains(&operations.len())
        || !operations.iter().all(valid)
    {
        return None;
    }
    Some(Value::Object(args.clone()))
}

pub(super) async fn prepare(
    host: &impl ReviewHost,
    view: &Materialized,
    journal: &mut journal::Journal<'_>,
    inspection: &mut prompt::Request,
) -> Result<Option<Value>> {
    if view.project_fingerprint().is_some() {
        return Ok(None);
    }
    let Some(request) = question(view.plan()) else {
        return Ok(None);
    };
    // Existing reviews retain their original step order and dispatch keys.
    if journal.started_with(&inspection.protocol).await? {
        return Ok(None);
    }
    let case = match journal.generate(host, &request).await? {
        journal::Answer::Calls { calls } => declaration(&calls),
        journal::Answer::Terminal(_) => None,
    };
    let Some(case) = case else {
        return Ok(Some(prompt::block(
            "The independent expected result was not recorded before inspection.",
        )));
    };
    let [Message::System(policy), Message::User(content)] =
        inspection.model.messages.as_mut_slice()
    else {
        return Err(invalid());
    };
    let [Content::Text(text)] = content.as_mut_slice() else {
        return Err(invalid());
    };
    let mut assignment: Value = serde_json::from_str(text)?;
    inspection.protocol = json!(["inspection-with-case/1", inspection.protocol, digest(&case)]);
    assignment["pre_inspection_case"] = case;
    *text = assignment.to_string();
    policy.push_str(concat!(
        " Your pre_inspection_case was recorded before any inspection. Treat it only as a prediction. ",
        "Compare its independently derived outcome with the observed behavior and cite a distinct ",
        "executed assertion for independent_composition. Explain material differences or missing coverage."
    ));
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_empty_case_verdict_or_side_action_can_authorize_inspection() {
        let build = |value: Value| ToolCall {
            name: RECORD.into(),
            call_id: "one".into(),
            arguments: value.as_object().unwrap().clone(),
        };
        let case = json!({"given":"0", "operations":["+1","-1"],"expected":"0"});
        let valid = build(case.clone());
        assert_eq!(
            declaration(std::slice::from_ref(&valid)),
            Some(case.clone())
        );
        for (key, value) in [
            ("given", json!("  ")),
            ("expected", json!(false)),
            ("operations", json!(["read"])),
            ("operations", json!(["read", ""])),
            ("status", json!("passed")),
            ("expected", json!("x".repeat(1025))),
        ] {
            let mut bad = case.clone();
            bad[key] = value;
            assert!(declaration(&[build(bad)]).is_none());
        }
        let mut read = valid.clone();
        read.name = "read_file".into();
        assert!(declaration(std::slice::from_ref(&read)).is_none());
        assert!(declaration(&[valid, read]).is_none());
    }
}
