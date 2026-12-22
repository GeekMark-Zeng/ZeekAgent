//! Infer a single declared input tree only for an unambiguous, verbose
//! unittest invocation with an explicit, local subdirectory.
use serde_json::{Value, json};

fn suite(args: &Value) -> Option<&str> {
    if args
        .as_object()?
        .keys()
        .any(|key| !matches!(key.as_str(), "program" | "argv" | "cwd" | "timeout_seconds"))
        || !matches!(args["program"].as_str(), Some("python" | "python3"))
    {
        return None;
    }
    let tree = args["cwd"].as_str()?;
    if tree.contains(['<', '>', '|', '"'])
        || tree.chars().any(char::is_control)
        || zeekagent_security::PathTarget::subtree(tree).is_err()
    {
        return None;
    }
    let args = args["argv"]
        .as_array()?
        .iter()
        .map(Value::as_str)
        .collect::<Option<Vec<_>>>()?;
    let args = args.strip_prefix(&["-B"]).unwrap_or(&args);
    let tail = args.strip_prefix(&["-m", "unittest"])?;
    let tail = tail.strip_prefix(&["discover"]).unwrap_or(tail);
    let ["-v" | "--verbose", selectors @ ..] = tail else {
        return None;
    };
    if selectors.iter().any(|s| {
        !s.split('.').all(|word| {
            word.chars()
                .next()
                .is_some_and(|first| first == '_' || first.is_alphabetic())
                && word.chars().all(|c| c == '_' || c.is_alphanumeric())
        })
    }) {
        return None;
    }
    Some(tree)
}

pub(super) fn normalize(args: &mut Value) {
    if let Some(path) = suite(args) {
        args["input_paths"] = json!([path]);
    }
    if args["program"] == "python3" {
        args["program"] = json!("python");
    }
    // Older minimal-mode transcripts may use this name. An explicit
    // remeasurement always has to identify an actual process.
    if args.get("remeasure_process_id").is_none() && args["remeasure"].is_string() {
        let raw = args.as_object_mut().unwrap();
        if let Some(id) = raw.remove("remeasure") {
            raw.insert("remeasure_process_id".into(), id);
        }
    }
}
