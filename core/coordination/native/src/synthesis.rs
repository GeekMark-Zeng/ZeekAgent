//! Separate decisions explicitly requested from HyperAgent from workspace
//! commands. The planner cannot declare an arbitrary requirement advisory.
use super::{Assignment, Invalid, Plan, directory::normalized, independent};
pub mod analysis;
use regex::Regex;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::LazyLock,
};

static ADDRESSED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)(?:^(?:[-*\d.)]+\s*)?(?:in|inside|for|at|workspace)\s+["\x60\u201c]?[\w/\\]|^(?:[-*\d.)]+\s*)?(?:\u8bf7\u5728|\u5728|\u8ba9|\u5de5\u4f5c\u533a)\s*["\u201c\x60]|^@[\w-])"#).unwrap()
});
static DECISION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)\b(?:go[/ -]no[- ]go|recommendation|consolidated (?:report|assessment)|combined report|release decision|overall (?:decision|verdict)|synthesize (?:the |all )?(?:results|findings))\b|(?:\u7ed9\u51fa|\u5f62\u6210|\u63d0\u51fa|\u6c47\u603b|\u7efc\u5408|\u7ed9.{1,14}\u4e00\u4efd).{0,75}(?:\u5efa\u8bae|\u7ed3\u8bba|\u51b3\u7b56|\u9a8c\u6536\u62a5\u544a|\u4ea4\u73ed\u62a5\u544a|\u7efc\u5408\u62a5\u544a)"#).unwrap()
});
static REQUEST: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)^(?:please\s+)?(?:give|provide|prepare|recommend|synthesi[sz]e|consolidate|combine|summarize|coordinate|organize|make|produce|based on|using the findings)\b|^(?:[^:\uff1a\uff0c,]{1,32}[:\uff1a]\s*)?(?:\u8bf7)?(?:\u73b0\u5728\u6d3e\u5de5|\u534f\u8c03|\u7ec4\u7ec7|\u5b9e\u9645\u6d3e\u5de5|\u6c47\u603b|\u7efc\u5408|\u7ed9|\u4e3a|\u6839\u636e|\u57fa\u4e8e|\u7ed3\u5408|\u5f62\u6210|\u63d0\u51fa|\u6700\u540e|\u6700\u7ec8)"#).unwrap()
});
static FRAME: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)^(?:(?:please\s+)?(?:coordinate|organize|dispatch|assign) (?:the |this |a |an )?[\w -]{1,90}(?:audit|review|work|tasks?)|[^\u3002\uff1b;\uff0c,]{0,42}(?:\u7ec4\u7ec7|\u534f\u8c03)(?:\u4e00\u6b21|\u672c\u6b21)?\u8de8\u5de5\u4f5c\u533a[^\u3002\uff1b;\uff0c,]{0,30}(?:\u8bc4\u5ba1|\u6838\u5bf9|\u5ba1\u8ba1)|(?:\u5728\u5404\u81ea\u5de5\u4f5c\u533a|\u8ba9(?:\u4ee5\u4e0b)?[\w]{0,5}\u5de5\u4f5c\u533a\u5206\u522b)(?:\u5b8c\u6210(?:\u4e0b\u5217|\u4ee5\u4e0b|\u5404\u81ea\u7684)(?:\u6838\u5bf9|\u5ba1\u8ba1|\u68c0\u67e5)(?:\u5e76(?:\u6b63\u5f0f)?\u9a8c\u6536)?|\u8bfb\u53d6(?:\u81ea\u5df1\u7684|\u5404\u81ea\u7684)?(?:\u539f\u59cb)?\u6750\u6599(?:[\uff0c,]\u62a5\u544a(?:\u5217\u51fa|\u6ce8\u660e)(?:\u53d1\u73b0|\u6570\u5b57|\u6587\u4ef6\u4f9d\u636e|\u6765\u6e90|\u7ed3\u8bba|\u98ce\u9669|\u8bc1\u636e|[\u3001\u53ca\u548c])+)?))$"#).unwrap()
});
static PROJECT_ACTION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)["\x60\u201c]|[\w-]+\.[a-z]{1,9}\b|\b(?:run|execute|deploy|modify|create|edit|delete|write to|save to|implement|repair|launch|upload|install|and (?:verify|test|audit|check|compare|inspect))\b|\u5199\u5165|\u6539\u52a8|\u4fee\u6539|\u6267\u884c\u547d\u4ee4|\u542f\u52a8|\u4fee\u590d|\u5220\u9664|\u65b0\u5efa|\u4fdd\u5b58\u5230|\u5b9e\u9645\u6062\u590d|\u90e8\u7f72\u5230|\u5e76(?:\u6838\u5bf9|\u68c0\u67e5|\u9a8c\u8bc1|\u8fd0\u884c)"#).unwrap()
});

#[derive(Debug)]
pub struct Allocation {
    pub orders: Vec<Assignment>,
    pub conclusions: Vec<Assignment>,
    pub read_only: bool,
    pub factual: bool,
}

/// An exact factual tail can replay signed findings. A recommendation,
/// release judgment, extra action or partial batch still needs its own owner.
fn factual_tail(
    plan: &Plan,
    source: &str,
    orders: &[Assignment],
    names: &BTreeSet<String>,
) -> bool {
    static BREAK: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\r?\n[ \t]*\r?\n").unwrap());
    static TAIL: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)^(?:(?:finally|lastly)[, ]+(?:please )?(?:report|list|summari[sz]e)\s+",
        r"(?:the\s+)?(?:tested deliveries|deliverables|workspace results|test results)",
        r"(?:[, ]+(?:and )?(?:arte?fact locations|test results|(?:known |remaining )?limitations))*\.?",
        r"|(?:\u6700\u540e|\u6700\u7ec8)[ \uff0c,]*(?:\u8bf7)?(?:\u5206\u522b)?",
        r"(?:\u5217\u51fa|\u6c47\u603b)(?:[\w]{1,4}\u9879)?\u4ea7\u7269\u7684?\u4f4d\u7f6e",
        r"[\u3001\uff0c,](?:\u771f\u5b9e|\u5b9e\u9645)?\u6d4b\u8bd5\u7ed3\u679c",
        r"(?:[\u548c\u3001\uff0c,](?:\u5269\u4f59|\u5df2\u77e5)?\u5c40\u9650)?",
        r"(?:[\uff0c,]\s*\u7ed9\u51fa\u8de8\u5de5\u4f5c\u533a\u7684?\u4ea4\u4ed8\u7ed3\u8bba)?",
        r"(?:[\uff0c,]\s*\u5e76?\u5bfc\u51fa(?:\u6b63\u5f0f)?(?:\u9a8c\u6536)?\u62a5\u544a)?\u3002?)$"
    )).unwrap()
    });
    let [header, locals @ .., tail] = orders else {
        return false;
    };
    if locals.len() < 2
        || locals.len() != plan.proposals.len()
        || names.len() != locals.len()
        || !header.separate_acceptance
        || header.participants.len() != locals.len()
        || tail.owner.is_some()
        || !tail.participants.is_empty()
        || !TAIL.is_match(&tail.text)
        || !independent::batch_order(source, &header.text, names)
    {
        return false;
    }
    let mut distinct = BTreeSet::new();
    let assigned = locals.iter().all(|s| {
        let Some(k) = s.owner else { return false };
        s.participants == [k]
            && distinct.insert(k)
            && plan.proposals[k]
                .workspace_reference
                .as_ref()
                .is_some_and(|name| {
                    super::directory::mentioned(&normalized(&s.text), &normalized(name))
                })
    });
    assigned
        && BREAK
            .split(source.trim())
            .map(str::trim)
            .eq(orders.iter().map(|s| s.text.as_str()))
}

fn conclusion(clause: &str) -> bool {
    if clause.ends_with(['?', '\u{ff1f}'])
        || ADDRESSED.is_match(clause)
        || PROJECT_ACTION.is_match(clause)
    {
        return false;
    }
    REQUEST.is_match(clause) && DECISION.is_match(clause)
}

fn frame(clause: &str) -> bool {
    FRAME.is_match(clause.trim_end_matches(['.', ';', '\u{3002}', '\u{ff1b}']))
}

/// Work orders must be bound before a coordinator can take ownership of any
/// aggregate outcome. An ambiguous clause remains visible and blocks dispatch.
pub fn allocate(plan: &Plan, revision: u64, source: &str) -> Result<Allocation, Invalid> {
    let mut orders = plan.assignments(&BTreeMap::from([(revision, source.into())]))?;
    let mut conclusions = vec![];
    let mut read_only = false;
    let total = plan.proposals.len();
    let anchored = orders
        .iter()
        .filter_map(|row| {
            let index = row.owner?;
            let key = normalized(plan.proposals[index].workspace_reference.as_deref()?);
            super::directory::mentioned(&normalized(&row.text), &key).then_some((index, key))
        })
        .collect::<BTreeMap<_, _>>();
    let names = anchored.values().cloned().collect::<BTreeSet<_>>();
    if total > 1 && names.len() == total {
        // One explicitly issued order per member. No free text is inferred
        // from merely having several proposed targets.
        if let Some(header) = source.lines().next().map(str::trim)
            && independent::batch_order(source, header, &names)
        {
            let start = source.chars().take_while(|c| c.is_whitespace()).count();
            let end = start + header.chars().count();
            let header_rows: Vec<_> = orders.iter().filter(|a| a.start < end).collect();
            if !header_rows.is_empty()
                && header_rows
                    .iter()
                    .all(|a| a.end <= end && a.owner.is_none() && a.participants.is_empty())
            {
                orders.retain(|a| a.start >= end);
                orders.insert(
                    0,
                    Assignment {
                        revision,
                        start,
                        end,
                        text: header.to_string(),
                        owner: Some(0),
                        participants: (0..total).collect(),
                        separate_acceptance: true,
                    },
                );
            }
        }
    }
    let addressed = orders.iter().any(|r| {
        r.owner.is_some()
            && (ADDRESSED.is_match(&r.text) || r.owner.is_some_and(|o| anchored.contains_key(&o)))
    });
    let factual = revision == 1 && factual_tail(plan, source, &orders, &names);
    if factual {
        conclusions.push(orders.pop().ok_or(Invalid::Unassigned)?);
    } else if addressed && DECISION.is_match(source) && !super::conversation::discussion(source) {
        let mut frames = vec![];
        for row in &orders {
            if row.owner.is_some() || !row.participants.is_empty() {
                continue;
            }
            if conclusion(&row.text) {
                conclusions.push(row.clone());
            } else if frame(&row.text) {
                frames.push(row.clone());
            }
        }
        if !conclusions.is_empty() {
            read_only = conclusions
                .iter()
                .chain(&frames)
                .any(|row| super::requires_read_only(&row.text));
            orders.retain(|row| !conclusions.contains(row) && !frames.contains(row));
        }
    }
    if orders.is_empty() {
        return Err(Invalid::Unassigned);
    }
    Ok(Allocation {
        orders,
        conclusions,
        read_only,
        factual,
    })
}

pub fn passages(body: &str) -> Vec<String> {
    // Preserve the exact words and punctuation. The verifier receives indexes,
    // never authority to write or substitute the quotation itself.
    let mut rows = vec![];
    let mut piece = String::new();
    let mut chars = body.chars().peekable();
    while let Some(c) = chars.next() {
        piece.push(c);
        if matches!(
            c,
            '\r' | '\n' | '\u{3002}' | '\u{ff01}' | '\u{ff1f}' | '\u{ff1b}'
        ) || (matches!(c, '.' | '!' | '?') && chars.peek().is_some_and(|v| v.is_whitespace()))
            || chars.peek().is_none()
        {
            if !piece.trim().is_empty() {
                rows.push(piece.trim().to_owned());
            }
            piece.clear()
        }
    }
    rows
}
