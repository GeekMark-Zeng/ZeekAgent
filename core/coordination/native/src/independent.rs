//! A repeated quotation is ambiguous unless each recipient is independently
//! addressed and the user actually asked for the same local check everywhere.
mod local;

use super::{
    Assignment, Invalid, Plan, conversation,
    directory::{mentioned, normalized},
};
use regex::Regex;
use std::{collections::BTreeSet, sync::LazyLock};

fn local_check(text: &str) -> bool {
    static DISTRIBUTIVE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
        r"(?i)\b(?:each (?:workspace|project)|separately|individually|independently)\b|\u5206\u522b|\u5404\u81ea").unwrap()
    });
    static CHECK: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"(?i)\b(?:tests?|verify|check|validate)\b|\u6d4b\u8bd5|\u9a8c\u6536|\u6838\u9a8c",
        )
        .unwrap()
    });
    static LIMIT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)[\r\n;:\uff1b\uff1a]|\b(?:not|except|unless|only|together|joint|combined|shared)\b|",
        r"[\u4e0d\u9664\u4ec5\u53ea]|\u5354\u540c|\u534f\u540c|\u5171\u540c|\u8054\u5408|\u8054\u8c03"
    )).unwrap()
    });
    DISTRIBUTIVE.is_match(text) && CHECK.is_match(text) && !LIMIT.is_match(text)
}

// In a batch order the common mandate must be the entire leading instruction,
// followed by one anchored section per recipient. Refuse examples and holds.
pub(super) static ORDER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\bone (?:independent |separate )?(?:work order|ticket|task) (?:per|for each) ",
        r"(?:workspace|project|team)\b|\u6bcf(?:\u7ec4|(?:\u4e2a)?(?:\u5de5\u4f5c\u533a|\u9879\u76ee))",
        r"\s*\u4e00(?:\u5f20|\u4e2a|\u4efd)?(?:\u72ec\u7acb)?(?:\u5de5\u5355|\u4efb\u52a1)"
    )).unwrap()
});

pub(super) fn batch_order(source: &str, header: &str, names: &BTreeSet<String>) -> bool {
    static ISSUE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:please\s+)?(?:assign|dispatch|start|implement|build|develop)\b|",
            r"^(?:\u8bf7)?(?:\u5728[^\n\u3002\uff1f?]{1,300})?",
            r"(?:\u73b0\u5728|\u7acb\u5373|\u5b9e\u9645|\u5206\u522b|\u5e76\u884c)*",
            r"(?:\u5f00\u53d1|\u5b9e\u73b0|\u6d3e\u5de5|\u6d3e\u53d1|\u542f\u52a8)"
        ))
        .unwrap()
    });
    static HOLD: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)\b(?:hypothetical|example only|discussion only|if approved|wait for (?:my )?approval)\b",
        r"|\b(?:after|when|once|until|if) (?:I|we|you) (?:have )?(?:approve|confirm|authorize)\b",
        r"|\b(?:only|just) (?:draft|discuss|describe|propose|plan)\b|\bplan only\b",
        r"|\b(?:do not|don't|never)\s+(?:dispatch|assign|implement|start|execute|act)\b",
        r"|\u7b49(?:\u6211|\u5f85)\u786e\u8ba4|(?:\u786e\u8ba4|\u6279\u51c6)\u540e",
        r"|(?:\u53ea|\u4ec5)(?:\u8349\u62df|\u89c4\u5212|\u8ba8\u8bba|\u63d0\u51fa\u65b9\u6848)"
    )).unwrap()
    });
    static SECTION: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?mi)^[ \t]*([\w][\w .-]{0,150}?)[ \t]*[:\uff1a][ \t]*",
        r"(?:(?:implement|build|develop|create|design|test|audit|verify|fix|update|check|inspect|review)\b|",
        r"\u5b9e\u73b0|\u5f00\u53d1|\u8bbe\u8ba1|\u642d\u5efa|\u6784\u5efa|\u6d4b\u8bd5|\u6838\u5bf9|\u9a8c\u8bc1|\u4fee\u590d)"
    )).unwrap()
    });
    if !ISSUE.is_match(header)
        || header.contains(['?', '\u{ff1f}'])
        || !ORDER.is_match(header)
        || HOLD.is_match(source)
        || conversation::discussion(source)
    {
        return false;
    }
    let mut sections = SECTION.captures_iter(source).peekable();
    if !sections
        .peek()
        .is_some_and(|m| source[..m.get(0).unwrap().start()].trim() == header.trim())
    {
        return false;
    }
    let seen: Vec<_> = sections.map(|m| normalized(&m[1])).collect();
    seen.len() == names.len() && seen.into_iter().collect::<BTreeSet<_>>() == *names
}

pub(super) fn combine(
    plan: &Plan,
    source: &str,
    rows: Vec<Assignment>,
) -> Result<Vec<Assignment>, Invalid> {
    if !rows
        .windows(2)
        .any(|p| p[0].start == p[1].start && p[0].end == p[1].end)
    {
        return Ok(rows);
    }
    let mut result = Vec::new();
    for group in rows.chunk_by(|a, b| a.start == b.start && a.end == b.end) {
        let mut first = group[0].clone();
        if group.len() > 1 {
            let mut names = BTreeSet::new();
            let mut owners = BTreeSet::new();
            let shared = normalized(&first.text);
            for assignment in group {
                let owner = assignment.owner.ok_or(Invalid::Overlap)?;
                let name = normalized(
                    plan.proposals[owner]
                        .workspace_reference
                        .as_deref()
                        .ok_or(Invalid::Overlap)?,
                );
                if assignment.participants != [owner]
                    || name.is_empty()
                    || mentioned(&shared, &name)
                    || !names.insert(name)
                    || !owners.insert(owner)
                {
                    return Err(Invalid::Overlap);
                }
            }
            let anchored = rows
                .iter()
                .filter(|a| a.text != first.text)
                .filter_map(|a| {
                    let name = normalized(plan.proposals[a.owner?].workspace_reference.as_deref()?);
                    mentioned(&normalized(&a.text), &name).then_some(name)
                })
                .collect::<BTreeSet<_>>();
            if names != anchored
                || (!local_check(&first.text) && !batch_order(source, &first.text, &names))
            {
                return Err(Invalid::Overlap);
            }
            first.owner = owners.first().copied();
            first.participants = owners.into_iter().collect();
            first.separate_acceptance = true;
        }
        result.push(first);
    }
    Ok(result)
}
