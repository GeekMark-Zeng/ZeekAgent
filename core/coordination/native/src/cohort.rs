//! The user may issue one common order for several independent recipients.
//! Derive the local label only from the confirmed header and recipient list.
//! The original text remains the authority for permissions and delivery.
use super::{
    directory::normalized,
    independent::{ORDER, batch_order},
};
use regex::Regex;
use std::{collections::BTreeSet, sync::LazyLock};

fn size(number: &str) -> Option<usize> {
    let number = number.to_ascii_lowercase();
    if number.bytes().all(|c| c.is_ascii_digit()) {
        return number.parse().ok();
    }
    if let Some(pos) = "zero one two three four five six seven eight nine ten eleven twelve"
        .split_whitespace()
        .position(|s| s == number)
    {
        return Some(pos);
    }
    let digit = |token: &str| -> Option<usize> {
        if token == "\u{4e24}" {
            return Some(2);
        }
        if token.chars().count() != 1 {
            return None;
        }
        "\u{96f6}\u{4e00}\u{4e8c}\u{4e09}\u{56db}\u{4e94}\u{516d}\u{4e03}\u{516b}\u{4e5d}"
            .chars()
            .position(|ch| token.starts_with(ch))
    };
    if let Some((t, u)) = number.split_once('\u{5341}') {
        let tens = if t.is_empty() { 1 } else { digit(t)? };
        let units = if u.is_empty() { 0 } else { digit(u)? };
        Some(10 * tens + units)
    } else {
        digit(&number)
    }
}

pub fn contribution(source: &str, header: &str, recipients: &[&str]) -> Option<String> {
    static COUNT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)(?:\b(?P<n>[0-9]+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)",
        r"\s+(?P<mods>(?:(?:independent|offline|separate|registered|local)\s+)*)(?P<type>projects|workspaces)\b)",
        r"|(?P<cn>[0-9]+|[\u96f6\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u4e24\u5341]+)",
        r"\u4e2a(?P<attr>(?:\u72ec\u7acb|\u79bb\u7ebf|\u5df2\u6ce8\u518c|\u672c\u5730|\s)*)(?P<entity>\u5de5\u4f5c\u533a|\u9879\u76ee)"
    )).unwrap()
    });
    static LIMIT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:each|per|at least|at most|minimum|maximum|combined|jointly)\b|",
            r"\u6bcf|\u81f3\u5c11|\u81f3\u591a|\u5408\u8ba1|\u8054\u5408"
        ))
        .unwrap()
    });
    static LEADER: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
        r"(?i)\b(assign|dispatch|start|build|implement|develop|create|the following|following|these|across|in|all)$"
    ).unwrap()
    });
    static CN: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(\u4ee5\u4e0b|\u8fd9|\u5f00\u53d1|\u5b9e\u73b0|\u521b\u5efa)$").unwrap()
    });
    static EXAMPLE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"(?s)\x60[^\x60]*\x60|"[^"]*"|\u201c[^\u201d]*\u201d|\u300c[^\u300d]*\u300d"#)
            .unwrap()
    });
    let names = recipients
        .iter()
        .map(|s| normalized(s))
        .collect::<BTreeSet<_>>();
    if names.len() < 2 || names.len() != recipients.len() || !batch_order(source, header, &names) {
        return None;
    }
    let quoted = EXAMPLE.find_iter(header).collect::<Vec<_>>();
    let marker = ORDER.find(header)?;
    let protected =
        |start: usize, end: usize| quoted.iter().any(|m| m.start() < end && m.end() > start);
    let prefix = &header[..marker.start()];
    if protected(marker.start(), marker.end()) || LIMIT.is_match(prefix) {
        return None;
    }
    let mut result = String::new();
    let mut prev = 0;
    for group in COUNT.captures_iter(prefix) {
        let interval = group.get(0)?;
        if protected(interval.start(), interval.end()) {
            continue;
        }
        let num = group.name("n").or_else(|| group.name("cn"))?;
        if size(num.as_str())? != recipients.len() {
            return None;
        }
        let before = prefix[..interval.start()].trim_end();
        let english = group.name("n").is_some();
        let leader = if english {
            LEADER.find(before)?
        } else {
            CN.find(before)?
        };
        let specific = matches!(
            leader.as_str().to_ascii_lowercase().as_str(),
            "the following" | "these" | "\u{4ee5}\u{4e0b}" | "\u{8fd9}"
        );
        let cut = if specific {
            leader.start()
        } else {
            interval.start()
        };
        result.push_str(prefix.get(prev..cut)?);
        if english {
            result.push_str(if specific { "this " } else { "one " });
            result.push_str(&group["mods"]);
            result.push_str(group["type"].get(..group["type"].len() - 1)?);
        } else {
            result.push_str(if specific {
                "\u{8fd9}\u{4e2a}"
            } else {
                "\u{4e00}\u{4e2a}"
            });
            result.push_str(&group["attr"]);
            result.push_str(&group["entity"]);
        }
        prev = interval.end();
    }
    result.push_str(&prefix[prev..]);
    let order = marker.as_str();
    let folded = order.to_ascii_lowercase();
    if folded.starts_with("one ") {
        let cut = folded.find(" per ").or_else(|| folded.find(" for each "))?;
        result.push_str(&order[..cut]);
        result.push_str(" for this workspace");
    } else {
        result.push_str("\u{672c}\u{5de5}\u{4f5c}\u{533a}");
        result.push_str(&order[order.find('\u{4e00}')?..]);
    }
    result.push_str(&header[marker.end()..]);
    Some(result)
}
