//! Resolve quotations on successful pages of the reporting invocation. A
//! directory listing, a path in a tool request or a previous reader's summary
//! is never substituted for the original file text.
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

use crate::{Error, Facts, Plan, Result, token};

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct SourceQuote {
    pub path: String,
    pub quote: String,
    pub start_line: Option<usize>,
}

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Citation {
    pub path: String,
    pub start_line: usize,
    pub end_line: usize,
    pub quote: String,
    pub digest: String,
    pub operation_ids: Vec<String>,
}

impl Citation {
    pub fn label(&self) -> String {
        let mut label = format!("{}:{}", self.path, self.start_line);
        if self.start_line != self.end_line {
            label.push_str(&format!("-{}", self.end_line));
        }
        label
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Finding {
    criterion_id: Option<String>,
    finding: String,
    citations: Vec<SourceQuote>,
    #[serde(default)]
    removed_paths: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Review {
    observations: Vec<Finding>,
}

fn lines(text: &str) -> Vec<&str> {
    let mut output = Vec::new();
    let mut start = 0;
    let mut input = text.char_indices().peekable();
    while let Some((i, c)) = input.next() {
        if !matches!(
            c,
            '\n' | '\r' | '\x0b' | '\x0c' | '\x1c'..='\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}'
        ) {
            continue;
        }
        output.push(&text[start..i]);
        start = i + c.len_utf8();
        if c == '\r' && input.peek().is_some_and(|(_, ch)| *ch == '\n') {
            input.next();
            start += 1;
        }
    }
    if start < text.len() {
        output.push(&text[start..]);
    }
    output
}

pub(crate) struct Pages<'a> {
    scope: &'a Plan,
    visible: BTreeMap<&'a str, BTreeMap<usize, (&'a str, &'a str)>>,
    stale: BTreeSet<&'a str>,
}

impl<'a> Pages<'a> {
    pub fn collect(plan: &'a Plan, facts: &'a Facts) -> Result<Self> {
        let mut found = Self {
            scope: plan,
            visible: BTreeMap::new(),
            stale: BTreeSet::new(),
        };
        let mut checked: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
        let mut operations = BTreeSet::new();
        for receipt in &facts.reads {
            if !receipt.paired_success
                || !token(&receipt.operation_id)
                || receipt.scope != plan.scope
                || receipt.actor != plan.observer
                || !facts.authorized.contains(&receipt.operation_id)
                || !plan.readable.contains(&receipt.path)
            {
                continue;
            }
            if !operations.insert(&receipt.operation_id) {
                return Err(Error::Record);
            }
            let Some(current) = plan.snapshot.manifest.files.get(&receipt.path) else {
                continue;
            };
            let Some(source) = facts.sources.get(&receipt.path) else {
                continue;
            };
            if receipt.snapshot_id != plan.snapshot.snapshot_id
                || receipt.capture_digest != plan.snapshot.capture_digest
                || current.digest != receipt.digest
            {
                found.stale.insert(&receipt.path);
                continue;
            }
            let original = checked.entry(receipt.path.as_str()).or_insert_with(|| {
                if !current.matches(source.as_bytes()) || source.contains('\0') {
                    return Vec::new();
                }
                lines(source.strip_prefix('\u{feff}').unwrap_or(source))
            });
            let start = receipt.start_line.checked_sub(1).ok_or(Error::Record)?;
            let page = lines(&receipt.text);
            if page.is_empty()
                || original.get(start..start.saturating_add(page.len())) != Some(&page[..])
            {
                continue;
            }
            let map = found.visible.entry(&receipt.path).or_default();
            for (offset, line) in page.into_iter().enumerate() {
                map.insert(start + offset + 1, (line, &receipt.operation_id));
            }
        }
        Ok(found)
    }

    pub fn observed(&self, path: &str) -> bool {
        self.visible.contains_key(path)
    }
    pub fn stale(&self, path: &str) -> bool {
        self.stale.contains(path)
    }

    pub fn locate(&self, reference: &SourceQuote) -> Result<Citation> {
        let quote = reference.quote.trim_matches(['\r', '\n']);
        if quote.trim().is_empty() || quote.chars().count() > 1024 {
            return Err(Error::Citation);
        }
        let data = lines(quote);
        let available = self
            .visible
            .get(reference.path.as_str())
            .ok_or(Error::Citation)?;
        let mut matched = None;
        for (&start, &(line, _)) in available {
            if reference.start_line.is_some_and(|n| n != start) || !line.contains(data[0]) {
                continue;
            }
            let end = start + data.len() - 1;
            if data.len() > 1
                && (!line.ends_with(data[0])
                    || !available
                        .get(&end)
                        .is_some_and(|(s, _)| s.starts_with(data[data.len() - 1]))
                    || data[1..data.len() - 1]
                        .iter()
                        .enumerate()
                        .any(|(n, expected)| {
                            available
                                .get(&(start + n + 1))
                                .is_none_or(|(s, _)| s != expected)
                        }))
            {
                continue;
            }
            if matched.is_some() {
                return Err(Error::Citation);
            }
            let operations: BTreeSet<_> = available
                .range(start..=end)
                .map(|(_, (_, id))| (*id).to_owned())
                .collect();
            matched = Some(Citation {
                path: reference.path.clone(),
                start_line: start,
                end_line: end,
                quote: quote.into(),
                digest: self.scope.snapshot.manifest.files[&reference.path]
                    .digest
                    .clone(),
                operation_ids: operations.into_iter().collect(),
            });
        }
        matched.ok_or(Error::Citation)
    }
}

pub fn locate_quote(plan: &Plan, facts: &Facts, reference: &SourceQuote) -> Result<Citation> {
    plan.validate()?;
    Pages::collect(plan, facts)?.locate(reference)
}

pub(crate) fn handwritten(text: &str) -> bool {
    static LOCATION: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
        r#"(?i)[\w.-]+\.\w+[\x60'"]?\s*[:#]\s*L?\d|\blines?\s+\d|\u7b2c\s*\d+[\s,\-\u2013\u81f3\d]*\u884c"#
    ).unwrap()
    });
    LOCATION.is_match(text)
}

pub(crate) type Resolved = (Value, BTreeMap<usize, Vec<Citation>>);

pub(crate) fn observations(plan: &Plan, pages: &Pages<'_>, candidate: Value) -> Result<Resolved> {
    if plan.requires_process
        || !plan.observer.read_only
        || plan.passages.is_empty()
        || plan.passages.iter().any(|source| source.requires_execution)
    {
        return Err(Error::Report);
    }
    let review = if candidate.get("observations").is_some() {
        serde_json::from_value::<Review>(candidate).map_err(|_| Error::Report)?
    } else {
        Review {
            observations: vec![serde_json::from_value(candidate).map_err(|_| Error::Report)?],
        }
    };
    if !(1..=64).contains(&review.observations.len()) {
        return Err(Error::Report);
    }
    let mut items = Vec::new();
    let mut paths = BTreeSet::new();
    let mut removed = BTreeSet::new();
    let mut citations = BTreeMap::new();
    for observation in review.observations {
        let source = plan
            .passages
            .iter()
            .find(|p| {
                observation
                    .criterion_id
                    .as_ref()
                    .map_or(plan.passages.len() == 1, |s| *s == p.criterion_id())
            })
            .ok_or(Error::Report)?;
        let finding = observation.finding.trim();
        if finding.is_empty()
            || finding.chars().count() > 2048
            || handwritten(finding)
            || !(1..=64).contains(&observation.citations.len())
        {
            return Err(Error::Citation);
        }
        let mut evidence = finding.to_owned();
        let mut retired = observation.removed_paths;
        removed.extend(retired.iter().cloned());
        let mut group = Vec::new();
        let mut add = |body: &str, refs: Vec<Citation>| -> Result<()> {
            if refs.is_empty() || items.len() == 64 {
                return Err(Error::Limit);
            }
            let observed: BTreeSet<_> = refs.iter().map(|c| c.path.clone()).collect();
            paths.extend(observed.iter().cloned());
            citations.insert(items.len(), refs);
            let mut item = json!({
                "criterion_id":source.criterion_id(),"requirement":source.text,"status":"passed",
                "evidence_kind":"inspection","evidence":body,"dependency_paths":observed,"process_ids":[],
            });
            if !retired.is_empty() {
                item["removed_paths"] = json!(std::mem::take(&mut retired));
            }
            items.push(item);
            Ok(())
        };
        for quote in observation.citations {
            let resolved = pages.locate(&quote)?;
            let line = format!("\n{}  {}", resolved.label(), resolved.quote);
            if finding.chars().count() + line.chars().count() > 4096 {
                return Err(Error::Limit);
            }
            if evidence.chars().count() + line.chars().count() > 4096 {
                add(&evidence, std::mem::take(&mut group))?;
                evidence = finding.to_owned();
            }
            group.push(resolved);
            evidence.push_str(&line);
        }
        add(&evidence, group)?;
    }
    Ok((
        json!({
            "status":"passed","summary":"Source observations resolved against the current pages.",
            "findings":[],"dependency_paths":paths,"affected_paths":removed,"process_ids":[],"acceptance_items":items,
        }),
        citations,
    ))
}
