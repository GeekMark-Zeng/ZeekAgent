//! Establish ownership and the original text before a reviewer sees any test
//! expectations. Intent may add criteria, never replace an original passage.
use crate::{Coverage, Criterion, Error, Kind, Passage, Result, Strategy, Viewport, digest, token};
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

mod observed;
mod rendered;
mod retries;

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Requirements {
    pub owner: String,
    pub original: BTreeMap<String, String>,
    pub passages: Vec<Passage>,
    pub criteria: Vec<Criterion>,
    pub coverage: Vec<Coverage>,
    pub requires_independent: bool,
    pub requires_process: bool,
    pub automatic: bool,
    pub max_repairs: u8,
    pub cli_entry: Option<String>,
    pub post_recovery_write: BTreeSet<String>,
}

static CONNECTIVE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
    r"(?i)^(?:and|or|also|then|and then|but|as well as|plus|with|",
    r"\u5e76(?:\u4e14)?|\u548c|\u4ee5\u53ca|\u4e0e|\u6216(?:\u8005)?|\u7136\u540e|\u540c\u65f6|\u8fd8\u6709)$"
)).unwrap()
});

pub fn substantive(text: &str) -> bool {
    let inner = text.trim_matches(|c: char| !c.is_alphanumeric());
    !inner.is_empty() && !CONNECTIVE.is_match(inner)
}

pub fn portions(text: &str) -> Result<Vec<(usize, usize, String)>> {
    if text.is_empty() || text.len() > 1024 * 1024 || text.contains('\0') {
        return Err(Error::Plan);
    }
    let mut result = Vec::new();
    let mut offset = 0;
    let mut span = String::new();
    let mut iter = text.chars().peekable();
    let mut code = false;
    let mut count = 0;
    while let Some(c) = iter.next() {
        span.push(c);
        count += 1;
        if c == '`' {
            code = !code
        }
        if !code
            && (matches!(
                c,
                '\n' | '\r' | '\u{3002}' | '\u{ff1b}' | '\u{ff01}' | '\u{ff1f}' | ';'
            ) || matches!(c, '.' | '?' | '!') && iter.peek().is_some_and(|c| c.is_whitespace()))
            || count >= 1800 && c.is_whitespace()
            || count == 1950
            || iter.peek().is_none()
        {
            let inner = span.trim();
            if substantive(inner) {
                let start = offset + span.chars().take_while(|c| c.is_whitespace()).count();
                result.push((start, start + inner.chars().count(), inner.to_owned()));
                if result.len() > 256 {
                    return Err(Error::Limit);
                }
            }
            span.clear();
            offset += count;
            count = 0;
        }
    }
    if result.is_empty() {
        return Err(Error::Plan);
    }
    Ok(result)
}

static DATA: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
    r"(?i)\b(?:database|sqlite|ledgers?|transactions?|idempoten(?:t|cy)|concurren(?:t|cy)|balances?|",
    r"data integrity|inventory|import and export|referential integrity)\b|",
    r"\u6570\u636e\u5e93|\u8d26\u672c|\u4e8b\u52a1|\u5e42\u7b49|\u6570\u636e\u5b8c\u6574|\u5e76\u53d1|",
    r"\u5e93\u5b58|\u4f59\u989d|\u91d1\u989d"
)).unwrap()
});
static RISK: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
    r"(?i)\b(?:security|authorization|migration|isolation|permissions?|credentials?|authentication|",
    r"recovery|payments?|deployments?|sandbox)\b|\u6743\u9650|\u5b89\u5168|\u6062\u590d|\u8fc1\u79fb|",
    r"\u9694\u79bb|\u6c99\u7bb1|\u652f\u4ed8|\u8ba4\u8bc1"
)).unwrap()
});
static DOC: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
    r"(?i)^\s*(?:(?:update|write|edit|add|include|document)\s+(?:a |the )?)?(?:readme\b|documentation\b)|",
    r"^(?:\u8865\u5145|\u63d0\u4f9b|\u7f16\u5199)?(?:readme\b|\u6587\u6863)"
)).unwrap()
});
static RESTART: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
    r"(?i)restart|after reopening|survive reload|\u91cd\u542f|\u5237\u65b0\u540e|\u91cd\u65b0\u6253\u5f00"
).unwrap()
});

impl Requirements {
    /// A named inspection or explicit evidence request is substantive even
    /// when the action itself has no side effects. Runtime observations can
    /// add requirements and never remove one inferred here.
    pub fn requests_evidence(text: &str) -> bool {
        static REVIEW: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(concat!(
            r"(?i)\b(?:verify|audit|inspect|validate|acceptance|review|check|test|implement|develop|create|edit|fix|rewrite)\b|",
            r"(?:\b(?:read|summarize|compare|explain)\b|\u9605\u8bfb|\u8bfb\u53d6|\u603b\u7ed3|",
            r"\u6bd4\u8f83|\u5bf9\u6bd4|\u89e3\u91ca)[^\n]*(?:<path>|\.[a-z0-9]{1,12}\b)|",
            r"\u9a8c\u6536|\u9a8c\u8bc1|\u5ba1\u67e5|\u68c0\u67e5|\u6838\u5bf9|",
            r"\u4fee\u6539|\u5b9e\u73b0|\u5f00\u53d1|\u65b0\u5efa|\u4fee\u590d"
        )).unwrap()
        });
        static CHANGE: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(concat!(
                r"(?im)(?:^|[;,!?]|\.\s)\s*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?",
                r"(?:change|replace|modify|update|delete|remove|rename|move|patch)\b|",
                r"\b(?:write|add|save)\b[^\n]*<path>|",
                r"<path>\s*[,]?\s*(?:please\s+)?(?:replace|change|update|modify|remove|delete)\b|",
                r"\u521b\u5efa|\u66ff\u6362|\u6539\u4e3a|\u6539\u6210|\u65b0\u589e|\u5199\u5165|\u5220\u9664|\u91cd\u547d\u540d"
            )).unwrap()
        });
        let words = instruction_text(text);
        REVIEW.is_match(&words) || CHANGE.is_match(&words) || execution_requested(&words)
    }

    pub fn for_turn(
        input_id: &str,
        text: &str,
        owner: &str,
        requires_process: bool,
    ) -> Result<Self> {
        if !token(owner) {
            return Err(Error::Plan);
        }
        let mut policy = Self {
            owner: owner.to_owned(),
            automatic: true,
            max_repairs: 2,
            ..Default::default()
        };
        policy.extend_turn(input_id, text, requires_process)?;
        Ok(policy)
    }

    pub fn extend_turn(
        &mut self,
        input_id: &str,
        text: &str,
        requires_process: bool,
    ) -> Result<()> {
        if !token(input_id) || self.original.contains_key(input_id) {
            return Err(Error::Plan);
        }
        let rows = portions(text)?;
        if rows.len() + self.passages.len() > 256 {
            return Err(Error::Limit);
        }
        self.original.insert(input_id.into(), text.into());
        self.requires_process |= requires_process;
        self.requires_independent |=
            requires_process && (DATA.is_match(text) || RISK.is_match(text));
        for (start, end, body) in rows {
            self.passages.push(Passage {
                input_id: input_id.into(),
                start,
                end,
                owner: self.owner.clone(),
                requires_execution: requires_process && !DOC.is_match(&body),
                work_item_id: None,
                text: body,
            });
        }
        Ok(())
    }

    /// Merge service decisions with the original text. Reapplying this method
    /// on recovery is idempotent. Existing stronger obligations always win.
    pub fn protect(&mut self, strategy: Strategy, rendered: bool) -> Result<()> {
        if self.passages.is_empty() || !self.complete_originals() {
            return Err(Error::Plan);
        }
        self.requires_independent |= strategy == Strategy::Goal;
        if !self.requires_process {
            return Ok(());
        }
        let data = self.original.values().any(|s| DATA.is_match(s));
        let retries = retries::required(&self.passages);
        for p in &self.passages {
            if !p.requires_execution {
                continue;
            }
            let persistent = RESTART.is_match(&p.text);
            if !persistent && retries.is_empty() {
                continue;
            }
            let id = p.criterion_id();
            let retry = retries.contains(&id);
            if !persistent && !retry {
                continue;
            }
            if let Some(c) = self.criteria.iter_mut().find(|c| c.id == id) {
                if c.requirement != p.text
                    || retry
                        && (!matches!(c.kind, Kind::Behavior | Kind::Editing | Kind::Transaction)
                            || c.viewport != Viewport::Any)
                {
                    return Err(Error::Plan);
                }
                c.persistent |= persistent;
            } else if retry
                || !self
                    .criteria
                    .iter()
                    .any(|c| c.requirement == p.text && c.persistent)
            {
                self.criteria.push(Criterion {
                    id,
                    requirement: p.text.clone(),
                    kind: Kind::Behavior,
                    viewport: Viewport::Any,
                    persistent,
                });
            }
        }
        if data && !self.criteria.iter().any(|c| c.kind == Kind::DataSemantics) {
            let text = concat!(
                "Reject semantically invalid values of correct primitive types and accept ",
                "valid boundaries through the real input path. Cover applicable calendar validity, ",
                "numeric ranges and exact aggregates; parsing alone is not semantic validity."
            );
            let id = digest(&json!({"requirement":text,"kind":"data_semantics",
                "viewports":[],"persistent":false,"viewport":"any"}));
            self.criteria.push(Criterion {
                id: format!("criterion:{}", &id[7..]),
                requirement: text.into(),
                kind: Kind::DataSemantics,
                viewport: Viewport::Any,
                persistent: false,
            });
        }
        if data {
            self.data_coverage(strategy, rendered);
        }
        rendered::protect(self, rendered)?;
        let backup = self.criteria.iter().any(|c| c.kind == Kind::BackupRestore);
        if rendered && (backup || data && self.criteria.iter().any(|c| c.persistent)) {
            self.require("saved_backup_recovery","Export populated data, corrupt the stored JSON, reload and prove unreadable bytes are protected. Import the exact backup and verify recovery immediately and after reopening.",true,!backup);
        }
        if self.criteria.len() > 40 {
            return Err(Error::Limit);
        }
        Ok(())
    }

    /// Early outline only. The final plan always uses the actual files, actor,
    /// policy and project checks. User text never supplies a coverage key.
    pub fn test_outline(text: &str, strategy: Strategy) -> Vec<Coverage> {
        if !DATA.is_match(text) || !Self::requests_execution(text) {
            return vec![];
        }
        let mut outline = Self::default();
        outline.data_coverage(strategy, false);
        outline.coverage
    }

    /// The early outline cannot select from the workspace. Use only a
    /// declared entry, then resolve it again against the frozen changes.
    pub fn names_node_entry(text: &str) -> bool {
        let input = BTreeMap::from([("request".into(), text.to_owned())]);
        matches!(entry(&input, &BTreeSet::new()), Entry::Assigned(path) if crate::javascript::script(path))
    }

    pub fn requests_measurement(text: &str) -> bool {
        static MEASURE: LazyLock<Regex> = LazyLock::new(|| {
            Regex::new(concat!(
                r"(?i)\b(?:benchmarks?|throughput|load test|requests per second)\b|",
                r"\u57fa\u51c6|\u541e\u5410(?:\u91cf|\u7387)|\u538b\u6d4b"
            ))
            .unwrap()
        });
        requested(&instruction_text(text), &MEASURE)
    }

    /// Only dimensions owned by the built-in test policy can authorize a
    /// supplement. Derive the wording from the policy, never a review note.
    pub(crate) fn test_rule(id: &str) -> Option<&'static Coverage> {
        static RULES: LazyLock<Vec<Coverage>> = LazyLock::new(|| {
            let mut defaults = Requirements::default();
            defaults.data_coverage(Strategy::Goal, false);
            defaults.coverage
        });
        RULES
            .iter()
            .find(|rule| rule.id == id && !rule.browser_required)
    }

    fn data_coverage(&mut self, strategy: Strategy, rendered: bool) {
        self.require(
            "input_types",
            concat!(
                "Check wrong input types and accepted boundary values, including types retained by ",
                "the next action.",
            ),
            false,
            false,
        );
        self.require(
            "entity_identity",
            concat!(
                "Distinguish entity collisions from repeated references. Verify that IDs remain ",
                "unambiguous during creation, import and update. If inapplicable, inspect the ",
                "original source.",
            ),
            false,
            true,
        );
        self.require(
            "relationship_integrity",
            concat!(
                "Verify identity, totals and multiplicity for repeated, shared or dangling links. ",
                "Check persistence and the next dependent action or cite the absence of such ",
                "relationships.",
            ),
            false,
            true,
        );
        self.require(
            "accepted_transition",
            concat!(
                "Exercise a valid boundary through the actual entry, perform a dependent action ",
                "and check resulting totals and saved state.",
            ),
            rendered,
            false,
        );
        self.require(
            "failure_recovery",
            concat!(
                "Check that a failed change does not partially commit or falsely succeed. Perform ",
                "the next valid operation, reopen persisted data and check consistency.",
            ),
            false,
            false,
        );
        if strategy == Strategy::Goal {
            self.require(
                "independent_composition",
                concat!(
                    "Independently derive a high-risk combination from the public contract before ",
                    "reading the tests. Calculate the expected result independently and cite a ",
                    "distinct assertion.",
                ),
                rendered,
                false,
            );
        }
    }

    fn require(&mut self, id: &str, requirement: &str, browser: bool, inspection: bool) {
        if let Some(prior) = self.coverage.iter_mut().find(|v| v.id == id) {
            prior.browser_required |= browser;
            prior.inspection_allowed &= inspection;
        } else {
            self.coverage.push(Coverage {
                id: id.into(),
                requirement: requirement.into(),
                browser_required: browser,
                inspection_allowed: inspection,
            });
        }
    }

    pub fn complete_originals(&self) -> bool {
        self.original.iter().all(|(input, text)| {
            let mut spans = self
                .passages
                .iter()
                .filter(|p| p.input_id == *input)
                .collect::<Vec<_>>();
            spans.sort_by_key(|p| p.start);
            let mut end = 0;
            let characters = text.chars().collect::<Vec<_>>();
            for p in spans {
                if !p.valid(&self.original, &self.owner)
                    || p.start < end
                    || substantive(&characters[end..p.start].iter().collect::<String>())
                {
                    return false;
                }
                end = p.end;
            }
            !substantive(&characters[end..].iter().collect::<String>())
        })
    }
}

// A path names the object of a request. Its directories are neither
// instructions to execute a command nor restrictions on verification.
// Never apply this lexical projection to recorded requirements or citations.
fn instruction_text(input: &str) -> std::borrow::Cow<'_, str> {
    static PATHS: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r#"(?x)"#,
            r#""(?:[A-Za-z]:|\.\.?)?[\\/][^"\r\n]*"|"#,
            r#"'(?:[A-Za-z]:|\.\.?)?[\\/][^'\r\n]*'|"#,
            r"\x60(?:[A-Za-z]:|\.\.?)?[\\/][^\x60\r\n]*\x60|",
            r"(?:[A-Za-z]:[\\/]|(?:^|[\s(\[{])(?:\.\.?)?[\\/]|\\\\)",
            r#"[^\s\x60"'<>()\[\]{},;!?\u3002\uff0c\uff1b\uff01\uff1f]+|"#,
            // A bare filename or a relative file path. A slash alone can
            // also join two directives, such as "Build/test both products".
            r#"(?i:(?:\b(?:in|under|at|from|contains|directory|path|folder)\s+|["'\x60])"#,
            r"(?:[\w.~-]+[\\/])+[\w.~-]+|",
            r"(?:[a-z0-9_.~-]+[\\/])*[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.[a-z][a-z0-9]{0,11}\b)"
        ))
        .expect("valid path token grammar")
    });
    // Definitions are questions about a term. Keep mixed instructions,
    // project references and additional sentences outside this exemption.
    static CONCEPT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:what (?:is|are) [a-z0-9 '-]+|what does [a-z0-9 '-]+ mean|",
            r"how (?:does|do) [a-z0-9 '-]+ work|",
            r"(?:\u4ec0\u4e48\u662f[\p{Han}a-z0-9 ]+|[\p{Han}a-z0-9 ]+\u662f\u4ec0\u4e48(?:\u610f\u601d)?))",
            r"[?.\u3002\uff1f]?$"
        )).unwrap()
    });
    static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:please|and|then|also|this|my|our|your|current|last|latest|here)\b|",
            r"\u8bf7|\u7136\u540e|\u5e76|\u5f53\u524d|\u9879\u76ee|\u8fd9|\u6267\u884c|\u68c0\u67e5|\u4fee\u6539"
        )).unwrap()
    });
    let input = input.trim();
    if input.len() <= 384 && CONCEPT.is_match(input) && !DIRECTIVE.is_match(input) {
        return std::borrow::Cow::Borrowed("");
    }
    PATHS.replace_all(input, " <path> ")
}

static EXECUTION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
    r"(?i)\b(?:implement|develop|execute|build|test|run|exercise|replay|benchmark|deploy)\b|",
    r"\u4ece\u96f6|\u5b9e\u73b0|\u5f00\u53d1|\u8fd0\u884c|\u5b9e\u6d4b|\u8dd1\u4e00|\u6d4b\u8bd5|",
    r"\u56de\u653e|\u57fa\u51c6|\u9a8c\u8bc1\u884c\u4e3a"
)).unwrap()
});

static INSPECTION: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
    r"(?i)read.only|do not (?:run|execute|change|modify)|without (?:running|executing|changing)|",
    r"\u53ea\u8bfb|\u4ec5\u9605\u8bfb|\u4e0d\u4fee\u6539|\u4e0d\u6267\u884c|\u65e0\u9700\u8fd0\u884c"
)).unwrap()
});

fn execution_requested(text: &str) -> bool {
    if rendered::explicit_browser_run(text) {
        return true;
    }
    if !EXECUTION.is_match(text) {
        return false;
    }
    if !INSPECTION.is_match(text) {
        return true;
    }
    // Read-only execution can still be an explicit request.
    static EXPLICIT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:run|execute|replay) (?:a |the |all )?(?:tests?|checks?|benchmark|browser)\b|",
            r"\u5b9e\u9645\u8fd0\u884c|\u771f\u5b9e\u6d4f\u89c8\u5668|\u5b9e\u6d4b"
        )).unwrap()
    });
    EXPLICIT.is_match(text)
}

impl Requirements {
    /// A new execution is never authorized by this flag. Code edits and
    /// observed executions are separate, authoritative reasons for checking.
    pub fn requests_execution(text: &str) -> bool {
        execution_requested(&instruction_text(text))
    }

    /// Select from the original assignment and frozen changes only. A CLI
    /// witness must never substitute for browser evidence on a mixed project.
    pub fn select_entry(&mut self, changed: &BTreeSet<String>) {
        if !self.requires_process
            || self.cli_entry.is_some()
            || changed.iter().any(|p| web_source(p))
        {
            return;
        }
        if let Entry::Assigned(path) = entry(&self.original, changed) {
            self.cli_entry = Some(path.to_owned());
        }
    }
}

enum Entry<'a> {
    Assigned(&'a str),
    Multiple(Runtimes),
    Excluded,
}

#[derive(Clone, Copy)]
struct Runtimes {
    node: bool,
    python: bool,
}

impl Runtimes {
    fn requested(text: &str) -> Self {
        fn cli(runtime: &str) -> Regex {
            Regex::new(&format!(concat!(
                r"(?i)(?:\b{0}[\s-]+(?:cli|command[ -]line)\b|",
                r"{0}\s*\u547d\u4ee4\u884c|",
                r"\b(?:cli|command[ -]line (?:tool|program|utility))\s+(?:(?:written|built) )?in {0}\b)"
            ),runtime)).unwrap()
        }
        static NODE: LazyLock<Regex> = LazyLock::new(|| cli(r"node(?:\.js)?"));
        static PYTHON: LazyLock<Regex> = LazyLock::new(|| cli(r"python(?:3(?:\.\d+)?)?"));
        Self {
            node: requested(text, &NODE),
            python: requested(text, &PYTHON),
        }
    }

    fn allows(self, path: &str) -> bool {
        (!self.node || crate::javascript::script(path)) && (!self.python || path.ends_with(".py"))
    }
}

fn module_command(text: &str) -> bool {
    // A module command fixes the entry even with a quoted Windows launcher,
    // a version selector, or interpreter options before -m.
    static MODULE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r#"(?i)(?:^|[^a-z0-9_])py(?:thon)?w?(?:\d+(?:\.\d+)*t?)?(?:\.exe)?["'\x60]?\s+"#,
            r"(?:-(?:(?:X|W|-check-hash-based-pycs)\s+)?\S+\s+)*?",
            r#"-[bEiIOPqRsSuvx]*m\s*["'\x60]?([\w.]+)"#
        ))
        .unwrap()
    });
    MODULE.captures_iter(text).any(|m| {
        !matches!(
            m[1].trim_end_matches('.'),
            "unittest" | "pytest" | "compileall" | "py_compile"
        )
    })
}

fn entry<'a>(original: &'a BTreeMap<String, String>, changed: &'a BTreeSet<String>) -> Entry<'a> {
    static SPECIFIED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:cli|command[- ]line (?:tool|program|utility))\s+(?:named|called)\b|",
            r"\u547d\u4ee4\u884c(?:\u7a0b\u5e8f|\u5de5\u5177|\u811a\u672c)?\s*",
            r"(?:\u547d\u540d\u4e3a|\u540d\u4e3a|\u5165\u53e3\u4e3a)"
        ))
        .unwrap()
    });
    static CLI: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)(?:\b(?:python|node(?:\.js)?)\s+)?(?:\b(?:cli|command[ -]line)\b|\u547d\u4ee4\u884c|\u6807\u51c6\u8f93\u5165)")
            .unwrap()
    });
    static SCRIPT: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)\.(?:py|[cm]?js)(?:$|[^a-z0-9_])").unwrap());
    let mut runtimes = Runtimes {
        node: false,
        python: false,
    };
    for text in original.values() {
        let runtime = Runtimes::requested(text);
        runtimes.node |= runtime.node;
        runtimes.python |= runtime.python;
    }
    // A specified entry may predate the current edits. Its presence in
    // the authorized snapshot and launch records is checked separately.
    let Some(entries) = original
        .values()
        .flat_map(|s| named_entries(s))
        .collect::<Option<BTreeSet<_>>>()
    else {
        return Entry::Excluded;
    };
    let named = entries.first().copied();
    if entries.len() > 1
        || original.values().any(|text| module_command(text))
        || original.values().any(|text| requests_ui(text, named))
    {
        return Entry::Excluded;
    }
    if let Some(name) = named {
        // A bare name does not choose between two packages. Preserve the
        // actual relative path when the frozen changes identify one file.
        let mut matching = changed
            .iter()
            .filter(|path| path.rsplit('/').next() == Some(name));
        let entry = matching.next().map_or(name, String::as_str);
        if matching.next().is_none()
            && crate::path(entry)
            && product_source(entry)
            && runtimes.allows(entry)
            && entry.rsplit('/').next() != Some("__init__.py")
        {
            return Entry::Assigned(entry);
        }
        return Entry::Excluded;
    }
    if original.values().any(|text| SPECIFIED.is_match(text))
        || !original
            .values()
            .any(|text| requested(&instruction_text(text), &CLI))
        || original.values().any(|text| {
            SCRIPT.find_iter(text).any(|m| {
                let word = text[..m.start()]
                    .rsplit(char::is_whitespace)
                    .next()
                    .unwrap_or("");
                !word.eq_ignore_ascii_case("node")
                    || !m
                        .as_str()
                        .get(..3)
                        .is_some_and(|s| s.eq_ignore_ascii_case(".js"))
            })
        })
    {
        return Entry::Excluded;
    }
    let candidates = changed
        .iter()
        .map(String::as_str)
        .filter(|path| implicit_source(path))
        .collect::<Vec<_>>();
    // An initializer identifies a package boundary but is not an entry point.
    if let [entry] = candidates.as_slice()
        && runtimes.allows(entry)
        && entry.rsplit('/').next() != Some("__init__.py")
    {
        return Entry::Assigned(entry);
    }
    // A trailing separator matters here: pkg-old/ is not part of pkg/.
    let mut mains = candidates
        .iter()
        .copied()
        .filter(|path| path.rsplit('/').next() == Some("__main__.py"));
    let Some(main) = mains.next() else {
        return if candidates.len() > 1 {
            Entry::Multiple(runtimes)
        } else {
            Entry::Excluded
        };
    };
    if runtimes.allows(main)
        && mains.next().is_none()
        && let Some(root) = main.strip_suffix("__main__.py")
        && candidates.iter().all(|path| path.starts_with(root))
    {
        Entry::Assigned(main)
    } else {
        Entry::Excluded
    }
}

fn web_source(path: &str) -> bool {
    path.rsplit_once('.').is_some_and(|(_, ext)| {
        matches!(
            ext.to_ascii_lowercase().as_str(),
            "html" | "htm" | "jsx" | "tsx" | "vue" | "svelte"
        )
    })
}

// Names can only exclude a transient or measurement script. They cannot
// nominate an entry or make a test count as a launch.
fn auxiliary(path: &str) -> bool {
    path.split('/').any(|part| {
        let stem = if crate::javascript::script(part) {
            part.rsplit_once('.').map_or(part, |(s, _)| s)
        } else {
            part.strip_suffix(".py").unwrap_or(part)
        };
        let stem = stem.replace('-', "_");
        part.starts_with('.')
            || crate::benchmark_name(&stem)
            || stem.split('_').any(|word| {
                matches!(
                    word.to_ascii_lowercase().as_str(),
                    "tmp" | "temp" | "temporary" | "scratch" | "probe" | "probes" | "pycache"
                )
            })
    })
}

fn implicit_source(path: &str) -> bool {
    product_source(path) && !auxiliary(path)
}

fn product_source(path: &str) -> bool {
    crate::suite_language(path) && !crate::regression::test_source(path)
}

fn requests_ui(text: &str, named: Option<&str>) -> bool {
    static UI: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:browser(?: UI)?|web[ -]?page|html|desktop UI|front[- ]end|web UI)\b|",
            r"\u6d4f\u89c8\u5668(?:\u754c\u9762)?|\u7f51\u9875|\u56fe\u5f62\u754c\u9762"
        ))
        .unwrap()
    });
    static PAGE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"(?i)[\x60'"]?[a-z0-9_./\\~-]+\.(?:html?|jsx|tsx|vue|svelte)\b"#).unwrap()
    });
    // Keep page deliverables visible before masking file names. The entry
    // may contain non-ASCII words outside the general path token grammar.
    if requested(text, &PAGE) {
        return true;
    }
    let masked = named.map(|name| text.replace(name, " <path> "));
    requested(&instruction_text(masked.as_deref().unwrap_or(text)), &UI)
}

fn requested(source: &str, pattern: &Regex) -> bool {
    static EXCLUDED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)(?:\b(?:no|without|no need for|(?:do not|don't|never|must not) ",
            r"(?:add|build|create|implement|include|provide|require|need))\s+(?:(?:an?|any|the)\s+)?|",
            r"(?:\u65e0\u9700|\u4e0d(?:\u9700\u8981|\u8981\u6c42|\u7528|\u8981)|\u7981\u6b62)",
            r"\s*(?:\u6dfb\u52a0|\u5f00\u53d1|\u5b9e\u73b0|\u63d0\u4f9b|\u5305\u542b|\u521b\u5efa)?\s*)$"
        ))
        .unwrap()
    });
    static NOT_REQUIRED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)^\s+(?:is|are) not (?:needed|required|requested)\b").unwrap()
    });
    // Negation applies to that mention alone, never a later one.
    pattern.find_iter(source).any(|mention| {
        !EXCLUDED.is_match(&source[..mention.start()])
            && !NOT_REQUIRED.is_match(&source[mention.end()..])
    })
}

// A malformed named entry must not fall back to the only edited script.
fn named_entries(text: &str) -> impl Iterator<Item = Option<&str>> {
    // A declared invocation can disambiguate the shipped CLI from other
    // scripts in the same instruction. Incidental commands and flags cannot.
    static NODE_COMMAND: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?im)(?:^|[.!?;\u3002\uff01\uff1f\uff1b])[ \t]*",
            r"(?:(?:the[ \t]+)?(?:cli|command(?:[ -]line)?|usage)[ \t]*(?:is\b|:)|",
            r"(?:\u547d\u4ee4(?:\u884c)?|\u7528\u6cd5)[ \t]*(?:\u4e3a|[:\uff1a]))",
            r#"[ \t]*[\x60'"]?node(?:\.exe)?[ \t]+[\x60'"]?(?:\./)?"#,
            r"((?:[\p{Han}a-z0-9_][\p{Han}a-z0-9_.-]*/)*[\p{Han}a-z0-9_][\p{Han}a-z0-9_.-]*\.[cm]?js)"
        ))
        .unwrap()
    });
    static NAMED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)(?:(?:^|[^a-z0-9_])(?:cli|command[- ]line (?:tool|program|utility))",
            r"\s+(?:(?:in|named|called)\s+)?|",
            r"\u547d\u4ee4\u884c(?:\u7a0b\u5e8f|\u5de5\u5177|\u811a\u672c)?",
            r"(?:\s*(?:\u547d\u540d\u4e3a|\u540d\u4e3a|\u5165\u53e3\u4e3a)\s*|\s+))",
            r#"[\x60'"\u201c\u300c]?((?:[\p{Han}a-z0-9_-]+/)*[\p{Han}a-z0-9_-]+\.(?:py|[cm]?js))"#
        ))
        .unwrap()
    });
    static CONTINUED: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[\w./\\-]").unwrap());
    NAMED
        .captures_iter(text)
        .filter(|found| {
            let Some(name) = found.get(1) else {
                return true;
            };
            !(name.as_str().eq_ignore_ascii_case("node.js")
                && text[..name.start()]
                    .split_whitespace()
                    .next_back()
                    .is_some_and(|word| word.eq_ignore_ascii_case("in")))
        })
        .chain(NODE_COMMAND.captures_iter(text).filter(|found| {
            found
                .get(1)
                .is_some_and(|path| implicit_source(path.as_str()))
        }))
        .map(|found| {
            let name = found.get(1)?;
            let rest = &text[name.end()..];
            let terminator = rest
                .strip_prefix('.')
                .is_some_and(|tail| tail.chars().next().is_none_or(char::is_whitespace));
            (terminator || !CONTINUED.is_match(rest)).then_some(name.as_str())
        })
}
