//! Optional counterexamples for common input and storage boundaries.
//! Only use the already visible source. Probes contain no project strings
//! and cannot establish coverage, a product failure, or an execution grant.
use super::{Source, field, only, parse, script, unwrap};
use crate::Probe;
use regex::Regex;
use serde_json::json;
use std::{collections::BTreeMap, sync::LazyLock};

pub fn javascript_probes(path: &str, source: &str) -> Vec<Probe> {
    if !script(path)
        || source.len() > 128 * 1024
        || !(source.contains("JSON") && source.contains("Integer")
            || source.contains("node:sqlite"))
        || !crate::path(path)
        || crate::regression::test_source(path)
    {
        return vec![];
    }
    parse(source, |s| {
        let mut probes = Vec::new();
        if let Some(line) = integer_input(&s) {
            probes.push(Probe {
                kind: "precision_loss",
                line,
                inputs: json!(["1", "1.0000000000000001"]),
                check: concat!(
                    "Try these as raw JSON number tokens in an integer field. They round to the same JS number. ",
                    "Check acceptance and unchanged state after rejection. Do not stringify a pre-parsed value."
                ),
            });
        }
        if let Some(line) = replacement(&s) {
            probes.push(Probe {
                kind: "sqlite_replace",
                line,
                inputs: serde_json::Value::Null,
                check: concat!(
                    "UPDATE and DELETE guards may miss INSERT OR REPLACE on a separate connection. ",
                    "If immutability matters, check each unique key in a disposable database."
                ),
            });
        }
        Some(probes)
    }).unwrap_or_default()
}

fn integer_input(s: &Source<'_>) -> Option<usize> {
    let mut cli = None;
    let mut integer = false;
    for &node in &s.nodes {
        if node.kind() == "identifier" && matches!(s.value(node), "JSON" | "Number" | "process") {
            // Only consider builtins used as receivers. Be conservative if a
            // module binds these names locally or hands the objects elsewhere.
            let parent = node.parent()?;
            if parent.kind() != "member_expression" || field(parent, "object") != Some(node) {
                return None;
            }
        }
        match s.callee(node) {
            Some("Number.isInteger" | "Number.isSafeInteger") => integer = true,
            Some("JSON.parse") if cli.is_none() => {
                // A reviver can recover the original token from context.source.
                let Some(value) = field(node, "arguments").and_then(only).and_then(unwrap) else {
                    continue;
                };
                if value.kind() == "subscript_expression"
                    && field(value, "object").is_some_and(|obj| s.value(obj) == "process.argv")
                    || s.callee(value) == Some("process.argv.at")
                {
                    cli = Some(node.start_position().row + 1);
                }
            }
            _ => {}
        }
    }
    integer.then_some(cli).flatten()
}

fn replacement(s: &Source<'_>) -> Option<usize> {
    if !s.nodes.iter().any(|&n| s.module(n) == Some("node:sqlite")) {
        return None;
    }
    // Static SQL literals only. Dynamic SQL and ambiguous guards do not
    // establish anything about which writes are allowed by the database.
    static GUARD: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)(?:^|;)\s*create\s+trigger\s+(?:if\s+not\s+exists\s+)?[a-z_][a-z_0-9]*\s+",
            r"before\s+(insert|update|delete)\s+on\s+([a-z_][a-z_0-9]*)\b",
        ))
        .unwrap()
    });
    let mut guards = BTreeMap::new();
    for &node in &s.nodes {
        let Some(sql) = s.string(node) else { continue };
        for matches in GUARD.captures_iter(sql) {
            let (flags, line) = guards
                .entry(matches[2].to_ascii_lowercase())
                .or_insert((0u8, node.start_position().row + 1));
            let kind = &matches[1];
            *flags |= if kind.eq_ignore_ascii_case("insert") {
                4
            } else if kind.eq_ignore_ascii_case("update") {
                2
            } else {
                1
            };
            *line = (*line).min(node.start_position().row + 1);
        }
    }
    guards
        .into_values()
        .filter_map(|(mask, line)| (mask == 3).then_some(line))
        .min()
}
