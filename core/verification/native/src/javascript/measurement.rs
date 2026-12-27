//! A completed, authenticated process is still required. This pass only
//! determines whether its *single* JSON output is a dedicated timing sample.
use super::{Source, children, field, only, parse, unwrap};
use serde_json::Value;
use std::collections::BTreeMap;
use tree_sitter::Node;

#[derive(Clone, Copy, PartialEq)]
enum Timing {
    Clock(&'static str, usize),
    Elapsed,
}

fn reading(s: &Source<'_>, node: Node<'_>, vars: &BTreeMap<&str, Timing>) -> Option<Timing> {
    let node = unwrap(node)?;
    match node.kind() {
        "identifier" | "shorthand_property_identifier" => vars.get(s.value(node)).copied(),
        "binary_expression" => {
            let left = reading(s, field(node, "left")?, vars);
            let right = reading(s, field(node, "right")?, vars);
            match (left, s.value(field(node, "operator")?), right) {
                (Some(Timing::Clock(a, stop)), "-", Some(Timing::Clock(b, start)))
                    if a == b && stop > start =>
                {
                    Some(Timing::Elapsed)
                }
                (Some(Timing::Elapsed), "*" | "/" | "+" | "-", _)
                | (_, "*" | "/" | "+" | "-", Some(Timing::Elapsed)) => Some(Timing::Elapsed),
                _ => None,
            }
        }
        "call_expression" => {
            let name = s.callee(node)?;
            let arguments = field(node, "arguments")?;
            match name {
                "performance.now" | "process.hrtime.bigint"
                    if children(arguments).next().is_none() =>
                {
                    let clock = if name == "performance.now" {
                        "performance"
                    } else {
                        "hrtime"
                    };
                    Some(Timing::Clock(clock, node.start_byte()))
                }
                "Number" | "Math.round" | "Math.floor" | "Math.ceil" | "Math.trunc" => {
                    reading(s, only(arguments)?, vars)
                }
                _ if name.ends_with(".toFixed") && only(arguments)?.kind() == "number" => {
                    reading(s, field(field(node, "function")?, "object")?, vars)
                }
                _ => None,
            }
        }
        _ => None,
    }
}

fn direct(mut node: Node<'_>) -> bool {
    while let Some(parent) = node.parent() {
        match parent.kind() {
            "program" => return true,
            "expression_statement"
            | "statement_block"
            | "lexical_declaration"
            | "variable_declaration" => (),
            "try_statement" if field(parent, "body") == Some(node) => (),
            _ => return false,
        }
        node = parent;
    }
    false
}

fn report(
    s: &Source<'_>,
    call: Node<'_>,
    vars: &BTreeMap<&str, Timing>,
    output: &Value,
) -> Option<()> {
    if !direct(call) {
        return None;
    }
    let value = only(field(call, "arguments")?)?;
    let encoded = if s.callee(call) == Some("process.stdout.write")
        && value.kind() == "binary_expression"
        && s.value(field(value, "operator")?) == "+"
        && matches!(s.value(field(value, "right")?), r#""\n""# | r#"'\n'"#)
    {
        field(value, "left")?
    } else {
        value
    };
    if s.callee(encoded) != Some("JSON.stringify") {
        return None;
    }
    let object = only(field(encoded, "arguments")?)?;
    if object.kind() != "object" {
        return None;
    }
    let mut elapsed = false;
    let mut keys = std::collections::BTreeSet::new();
    for member in children(object) {
        let (key, expr) = match member.kind() {
            "pair" => {
                let key = field(member, "key")?;
                let text = match key.kind() {
                    "property_identifier" => s.value(key),
                    "string" => s.string(key)?,
                    _ => return None,
                };
                (text, field(member, "value")?)
            }
            "shorthand_property_identifier" => (s.value(member), member),
            _ => return None,
        };
        if !keys.insert(key) {
            return None;
        }
        let observed = output.get(key)?;
        if reading(s, expr, vars) == Some(Timing::Elapsed)
            && observed
                .as_f64()
                .is_some_and(|value| value.is_finite() && value > 0.0)
        {
            elapsed = true;
        }
    }
    (elapsed && keys.len() == output.as_object()?.len()).then_some(())
}

fn protected(name: &str) -> bool {
    matches!(
        name,
        "process"
            | "performance"
            | "console"
            | "JSON"
            | "Math"
            | "Number"
            | "require"
            | "globalThis"
    )
}

pub(in crate::javascript) fn inspect(s: Source<'_>, output: &Value) -> Option<()> {
    let mut vars = BTreeMap::new();
    let mut printed = false;
    for &node in &s.nodes {
        if let Some(module) = s.module(node) {
            if matches!(
                module.trim_start_matches("node:"),
                "test" | "child_process" | "worker_threads" | "cluster" | "vitest" | "jest" | "vm"
            ) {
                return None;
            }
            if node.kind() == "import_statement" {
                let binding = children(node).find(|n| n.kind() == "import_clause");
                if let Some(clause) = binding {
                    let label = s.value(clause).split_whitespace().collect::<String>();
                    for name in label.split(|c: char| !c.is_ascii_alphanumeric() && c != '_') {
                        if protected(name)
                            && !(name == "performance"
                                && label == "{performance}"
                                && matches!(module, "node:perf_hooks" | "perf_hooks"))
                        {
                            return None;
                        }
                    }
                }
            }
        }
        match node.kind() {
            "variable_declarator" => {
                let variable = field(node, "name")?;
                let name = s.value(variable);
                let Some(value) = field(node, "value") else {
                    if protected(name) || vars.contains_key(name) {
                        return None;
                    }
                    continue;
                };
                if variable.kind() != "identifier" {
                    if name
                        .split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
                        .any(protected)
                        && !(name.split_whitespace().collect::<String>() == "{performance}"
                            && matches!(s.module(value), Some("node:perf_hooks" | "perf_hooks")))
                    {
                        return None;
                    }
                    continue;
                }
                if protected(name) || vars.contains_key(name) {
                    return None;
                }
                if direct(node)
                    && let Some(timing) = reading(&s, value, &vars)
                {
                    vars.insert(name, timing);
                }
            }
            "call_expression" => match s.callee(node)? {
                "console.log" | "process.stdout.write" if !printed => {
                    report(&s, node, &vars, output)?;
                    printed = true;
                }
                "require" if s.module(node).is_none() => return None,
                "eval"
                | "Function"
                | "import"
                | "test"
                | "it"
                | "describe"
                | "process.stdout.write"
                | "process.exit"
                | "process.abort" => return None,
                other if other.starts_with("console.") => return None,
                _ => (),
            },
            "function_declaration" | "class_declaration" => {
                let name = s.value(field(node, "name")?);
                if protected(name) || name.starts_with("test_") {
                    return None;
                }
            }
            "assignment_expression" | "augmented_assignment_expression" | "update_expression" => {
                let base = s
                    .value(field(node, "left").or_else(|| field(node, "argument"))?)
                    .split(['.', '['])
                    .next()?;
                if protected(base) || vars.contains_key(base) {
                    return None;
                }
            }
            _ => (),
        }
    }
    printed.then_some(())
}

pub(crate) fn recorded(source: &str, output: &Value) -> Option<()> {
    parse(source, |s| inspect(s, output))
}
