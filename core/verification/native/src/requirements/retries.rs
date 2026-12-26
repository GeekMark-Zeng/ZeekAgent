//! A replay requirement belongs to the original assignment. Never infer one
//! from a proposed assertion, a test name or the text of a model answer.
use super::{Kind, Passage, Viewport, instruction_text};
use crate::Plan;
use regex::Regex;
use std::{collections::BTreeSet, sync::LazyLock};

static KEY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
    r"(?i)\b(?:same|reused|idempotency)[ -]key\b|\u540c(?:\u4e00|\u6837\u7684?)?\u952e|\u5e42\u7b49\u952e"
).unwrap()
});
static REPEAT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\bidempoten(?:t|cy)\b|\u5e42\u7b49").unwrap());
static SUCCESS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\bonly (?:on |for )?success(?:ful)?\b|\bsuccessful (?:requests?|operations?) only\b",
        r"|(?:\u4ec5|\u53ea).{0,8}\u6210\u529f|\u5931\u8d25.{0,6}\u4e0d\u5360\u7528"
    ))
    .unwrap()
});

static CONFLICT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:reject\w*|conflict\w*|refus\w*|different|changed|mismatched)\b",
        r"|\u62d2\u7edd|\u51b2\u7a81|\u4e0d\u540c|\u4e0d\u4e00\u81f4"
    ))
    .unwrap()
});
static QUALIFIER: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\b(?:idempoten(?:t|cy)|key)\b|\u5e42\u7b49|\u952e").unwrap());
static RELEASED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:failed|rejected) requests? (?:do(?:es)? not|don't|doesn't) ",
        r"(?:consume|reserve) (?:the |a )?key\b|",
        r"\u5931\u8d25(?:\u7684)?\u8bf7\u6c42\u4e0d(?:\u4f1a)?\u5360\u7528(?:\u5e42\u7b49)?\u952e"
    ))
    .unwrap()
});

fn qualified(text: &str) -> bool {
    RELEASED.is_match(text) || SUCCESS.is_match(text) && QUALIFIER.is_match(text)
}

fn belongs(a: &Passage, b: &Passage) -> bool {
    a.requires_execution
        && b.requires_execution
        && a.owner == b.owner
        && a.input_id == b.input_id
        && a.work_item_id == b.work_item_id
}

fn neighbors(first: usize, last: usize) -> impl Iterator<Item = usize> {
    std::iter::once(last + 1).chain(first.checked_sub(1))
}

pub(super) fn required(passages: &[Passage]) -> BTreeSet<String> {
    let mut keys = BTreeSet::new();
    for (i, p) in passages.iter().enumerate() {
        if !p.requires_execution || !REPEAT.is_match(&p.text) {
            continue;
        }
        let text = instruction_text(&p.text);
        if !REPEAT.is_match(&text) || SUCCESS.is_match(&text) || RELEASED.is_match(&text) {
            continue;
        }
        // A separate reference to a sorting key cannot turn a generic
        // idempotency request into a conflict-and-replay requirement.
        let mut first = i;
        let mut last = i;
        if !KEY.is_match(&text) {
            let related = neighbors(i, i).find(|&j| {
                passages.get(j).is_some_and(|other| {
                    let clause = instruction_text(&other.text);
                    belongs(p, other)
                        && !REPEAT.is_match(&clause)
                        && KEY.is_match(&clause)
                        && CONFLICT.is_match(&clause)
                        && !qualified(&clause)
                })
            });
            let Some(j) = related else { continue };
            first = first.min(j);
            last = last.max(j);
        }
        // Respect a directly attached success-only qualification. Never
        // transfer a condition across two messages, work items or owners.
        if neighbors(first, last).any(|j| {
            passages
                .get(j)
                .is_some_and(|other| belongs(p, other) && qualified(&instruction_text(&other.text)))
        }) {
            continue;
        }
        keys.insert(p.criterion_id());
    }
    keys
}

impl Plan {
    /// The reviewer and the final decision use the same server-owned list.
    pub fn keyed_retries(&self) -> BTreeSet<String> {
        if self.criteria.is_empty() {
            return BTreeSet::new();
        }
        let original = required(&self.passages);
        let assigned: BTreeSet<_> = self
            .passages
            .iter()
            .filter(|p| p.requires_execution && REPEAT.is_match(&p.text))
            .map(Passage::criterion_id)
            .collect();
        self.criteria
            .iter()
            .filter(|c| {
                matches!(c.kind, Kind::Behavior | Kind::Editing | Kind::Transaction)
                    && c.viewport == Viewport::Any
                    && (original.contains(&c.id)
                        || !assigned.contains(&c.id)
                            && KEY.is_match(&c.requirement)
                            && REPEAT.is_match(&c.requirement)
                            && !SUCCESS.is_match(&c.requirement))
            })
            .map(|c| c.id.clone())
            .collect()
    }
}
