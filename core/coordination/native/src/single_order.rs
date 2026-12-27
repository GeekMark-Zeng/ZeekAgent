//! A user may explicitly order one ticket while a planner models its local
//! stages separately. Only the original, fully attributable work can replace
//! those stages. A title or a shared workspace alone never grants this.
use super::{Claim, Invalid, Plan, Proposal, adoption, substantive, valid};
use regex::Regex;
use std::{
    collections::{BTreeMap, BTreeSet},
    ops::Range,
    sync::LazyLock,
};

static HEADER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)^\s*(?:(?:\u8bf7)?(?:\u73b0\u5728)?(?:\u7ed9|\u5411)[ \t]*",
        r"(?:\u5df2\u767b\u8bb0\u7684|\u5df2\u6ce8\u518c\u7684)?[ \t]*(?<zh>\w[\w.-]*)",
        r"[ \t]*\u5de5\u4f5c\u533a[ \t]*(?:\u6d3e\u53d1|\u4e0b\u53d1)[ \t]*(?:\u4e00|1)",
        r"\u5f20(?:\u72ec\u7acb)?(?:\u5f00\u53d1)?\u5de5\u5355|",
        r"(?:please[ \t]+)?(?:send|assign|dispatch)[ \t]+(?:one|a single)[ \t]+",
        r"(?:independent[ \t]+)?(?:development[ \t]+)?(?:ticket|work order|work item)[ \t]+",
        r"to[ \t]+(?:the[ \t]+)?(?<en>\w[\w.-]*)[ \t]+workspace)[ \t]*[,\uff0c:\uff1a][ \t]*"
    ))
    .unwrap()
});

/// A verified recipient is already the filesystem root. Return only the verbatim
/// suffix to the file policy classifier. This never changes the assigned source
/// or removes file, directory or permission instructions in the body.
pub fn file_instructions<'a>(text: &'a str, recipient: &str) -> &'a str {
    static ADDRESSED_HEADER: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^\s*(?:(?:\u8bf7)?(?:\u73b0\u5728)?(?:\u53ea|\u4ec5)?(?:\u7ed9|\u5411)[ \t]*",
            r"(?:\u5df2\u767b\u8bb0\u7684|\u5df2\u6ce8\u518c\u7684)?[ \t]*\u5de5\u4f5c\u533a",
            r"[ \t]*(?<zh>\w[\w.-]*)[ \t]*(?:\u6d3e\u53d1|\u4e0b\u53d1|\u5206\u6d3e)",
            r"[ \t]*(?:\u4e00|1)(?:\u5f20|\u4e2a|\u9879)(?:\u72ec\u7acb)?(?:\u5f00\u53d1)?",
            r"(?:\u5de5\u5355|\u4efb\u52a1)|",
            r"(?:please[ \t]+)?(?:send|assign|dispatch|delegate)[ \t]+(?:a|one|a single)[ \t]+",
            r"(?:independent[ \t]+)?(?:development[ \t]+)?(?:ticket|work order|work item|task)[ \t]+",
            r"(?:only[ \t]+)?to[ \t]+(?:the[ \t]+)?(?:registered[ \t]+)?workspace[ \t]+(?<en>\w[\w.-]*))",
            r"[ \t]*(?:[,\uff0c:\uff1a\u3002]|\.(?:\s|$))[ \t]*"
        ))
        .unwrap()
    });
    let Some(header) = HEADER
        .captures(text)
        .or_else(|| ADDRESSED_HEADER.captures(text))
    else {
        return text;
    };
    let body = &text[header.get(0).unwrap().end()..];
    if !body.trim().is_empty()
        && header
            .name("zh")
            .or_else(|| header.name("en"))
            .is_some_and(|m| m.as_str() == recipient)
    {
        body
    } else {
        text
    }
}

static OTHER_ORDER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:assign|dispatch|delegate|workspaces?|tickets?|handoffs?|work orders?|",
        r"separate (?:tasks?|reviews?)|reviewers?)\b|",
        r"\u5de5\u4f5c\u533a|\u5de5\u5355|\u6d3e\u53d1|\u5206\u6d3e|\u59d4\u6d3e|\u4ea4\u63a5|",
        r"\u53e6\u5f00|\u5206\u5f00|\u72ec\u7acb(?:\u590d\u6838|\u9a8c\u6536)|\u4f1a\u8bdd"
    ))
    .unwrap()
});

// A separately addressed instruction must not be rebound to the first
// project, even if the planner named only that project.
static ADDRESSED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?im)(?:^|[.!?;\u3002\uff01\uff1f\uff1b])[^\S\r\n]*(?:",
        r"(?:please[ \t]+)?(?:ask|tell)[ \t]+\w[\w .-]*?[ \t]+to[ \t]+\S|",
        r"(?:\u8bf7\s*)?(?:\u5728|\u8ba9|\u8bf7|\u9ebb\u70e6)[ \t]*\w[\w .-]*?[ \t]*",
        r"(?:\u4e2d)?(?:\u6838\u5bf9|\u68c0\u67e5|\u590d\u6838|\u9a8c\u8bc1|\u4fee\u590d|\u8865\u5145|\u786e\u8ba4)|",
        r"(?:(?:for|to)[ \t]+|(?:\u7ed9|\u8ba9|\u53d1\u7ed9)[ \t]*|@)?",
        r#"(?:["'\x60\u201c][^\r\n"'\x60\u201d]+["'\x60\u201d]|(?:[a-z]:[\\/]|/|(?:ws|hitem)_)[^\r\n;]*|"#,
        r"(?:session|development|run|turn|hreport|msg)_[a-f0-9]{32})[ \t]*[:\uff1a]|",
        r"(?:(?:for|to)[ \t]+|(?:\u7ed9|\u8ba9|\u53d1\u7ed9)[ \t]*|@)\w[\w .-]*[:\uff1a])"
    ))
    .unwrap()
});

pub(super) static NEW_TASK: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)(?:start|create|begin|open)[ \t]+(?:(?:a|an)[ \t]+)?",
        r"(?:new(?:[ \t]+independent)?|independent(?:[ \t]+new)?|separate|another)",
        r"[ \t]+(?:task|goal|development)\b|",
        r"(?:(?:\u65b0\u5efa|\u65b0\u589e)(?:\u4e00\u4e2a|\u4e00\u9879)?(?:\u72ec\u7acb\u7684?|\u65b0\u7684?)?|",
        r"(?:\u521b\u5efa|\u5f00\u59cb)(?:\u4e00\u4e2a|\u4e00\u9879)?",
        r"(?:\u65b0\u7684?(?:\u72ec\u7acb\u7684?)?|\u72ec\u7acb\u7684?))(?:\u4efb\u52a1|\u76ee\u6807)"
    ))
    .unwrap()
});

struct Stage<'a> {
    span: Range<usize>,
    owner: usize,
    source: &'a Claim,
}

// Identify complete sentences without treating examples, quoted punctuation
// or a period inside a path as boundaries for unquoted obligations.
pub(super) fn sentences(text: &str) -> Vec<Range<usize>> {
    static PART: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?m)^ {0,3}(?:(?<fence>\x60{3,}|~{3,})(?<rest>[^\n]*)|(?<quote>>[^\n]*))|",
            r#"(?<inline>"[^"\r\n]*"|\B'[^'\r\n]*'|\x60+[^\x60\r\n]*\x60+|"#,
            r"\u201c[^\u201d\r\n]*\u201d|\u300c[^\u300d\r\n]*\u300d)|",
            r"[.;!?\u3002\uff01\uff1f\uff1b]|\r\n|[\r\n]"
        ))
        .unwrap()
    });
    let mut start = 0;
    let mut fence: Option<&str> = None;
    let mut result = Vec::new();
    for part in PART.captures_iter(text) {
        let token = part.get(0).unwrap();
        if let Some(mark) = part.name("fence") {
            match fence {
                None => fence = Some(mark.as_str()),
                Some(old) if mark.as_str().starts_with(old) && part["rest"].trim().is_empty() => {
                    fence = None;
                    start = token.end();
                }
                _ => {}
            }
        } else if part.name("quote").is_some() {
            start = token.end();
        } else if fence.is_none() && part.name("inline").is_none() {
            if matches!(token.as_str(), "." | ";" | "!" | "?")
                && text[token.end()..]
                    .chars()
                    .next()
                    .is_some_and(|c| !c.is_whitespace())
            {
                continue;
            }
            result.push(start..token.end());
            start = token.end();
        }
    }
    if fence.is_none() && start < text.len() {
        result.push(start..text.len());
    }
    result
}

fn cardinality(text: &str) -> bool {
    static LIMIT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:(?:at most|only|no more than) (?:one|\d+) (?:[\w-]+ ){1,8}",
            r"(?:can|may|must|shall) [\w-]+\.|",
            r"[\w ]{1,64}?(?:\u53ea\u80fd|\u81f3\u591a|\u6700\u591a|\u4e0d\u8d85\u8fc7)",
            r"(?<bound>[\u4e00\u4e24\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341\u767e\u5343\d]{1,12}",
            r"[\w ]{1,24})\u3002)$"
        ))
        .unwrap()
    });
    static JOIN: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"(?i)\b(?:then|and|or)\b|\u5e76|\u518d|\u53e6|\u7136\u540e|\u540c\u65f6|\u4e14|\u6216",
        )
        .unwrap()
    });
    LIMIT
        .captures(text)
        .is_some_and(|found| !JOIN.is_match(found.name("bound").map_or(text, |b| b.as_str())))
}

fn supporting_items(text: &str) -> bool {
    static ITEM: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)^(?:(?:(?:English|Chinese|\u4e2d\u6587|\u82f1\u6587)[ \t]*)?",
            r"(?:README(?:\.md)?|docs?|documentation|\u6587\u6863|\u4f7f\u7528\u8bf4\u660e)|",
            r"(?:(?:repeatable|reproducible|automated|unit|integration)[ \t]+){0,3}tests?(?: suite)?|",
            r"(?:(?:\u53ef\u91cd\u590d|\u53ef\u590d\u73b0)\u7684?)?",
            r"(?:\u81ea\u52a8\u5316)?(?:\u5355\u5143|\u96c6\u6210)?\u6d4b\u8bd5(?:\u7528\u4f8b)?)$"
        ))
        .unwrap()
    });
    static SPLIT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)[,\uff0c\u3001](?:[ \t]+and\b)?|\band\b|[\u548c\u4e0e\u53ca]").unwrap()
    });
    let Some(rest) = text.strip_prefix([',', '\u{ff0c}', '\u{3001}']) else {
        return false;
    };
    text.chars().count() <= 256
        && SPLIT
            .split(rest.strip_suffix(['.', '\u{3002}']).unwrap_or(rest))
            .all(|item| ITEM.is_match(item.trim()))
}

fn continuation(
    text: &str,
    cursor: usize,
    left: usize,
    cache: &mut Option<Vec<Range<usize>>>,
) -> bool {
    let gap = text[cursor..left].trim();
    let limit = cardinality(gap);
    if !limit && !supporting_items(gap) {
        return false;
    }
    let ranges = cache.get_or_insert_with(|| sentences(text));
    let index = ranges.partition_point(|s| s.end <= cursor);
    ranges[index..]
        .iter()
        .take_while(|s| s.end <= left)
        .any(|s| {
            if limit {
                s.start >= cursor
                    && text[s.clone()].trim() == gap
                    && text[cursor..s.start].trim().is_empty()
            } else {
                s.start < cursor && text[s.end..left].trim().is_empty()
            }
        })
}

impl Plan {
    /// Call only for the first unprojected user input, without file handoffs.
    /// Validate the original graph before discarding internal dependencies.
    pub fn bind_single_order(&mut self, text: &str) -> Result<(), Invalid> {
        let Some(header) = HEADER.captures(text) else {
            return Ok(());
        };
        let recipient = header
            .name("zh")
            .or_else(|| header.name("en"))
            .unwrap()
            .as_str();
        let start = header.get(0).unwrap().end();
        let body = &text[start..];
        if recipient.chars().count() > 128
            || body.trim().is_empty()
            || self
                .proposals
                .iter()
                .any(|p| p.workspace_reference.as_deref() != Some(recipient))
            || OTHER_ORDER.is_match(body)
            || NEW_TASK.is_match(body)
        {
            return Ok(());
        }
        self.validate()?;
        if ADDRESSED.is_match(body)
            || adoption::existing(body)
            || !adoption::references(body).is_empty()
            || !self.covers_single_order(text, start)
        {
            if self.proposals.len() > 1 {
                // Preserve the more specific citation or participant failure.
                self.assignments(&BTreeMap::from([(1, text.to_owned())]))?;
                return Err(Invalid::Owner);
            }
            return Ok(());
        }
        let source = text.trim();
        self.proposals = vec![Proposal {
            outcome: source.to_owned(),
            workspace_reference: Some(recipient.to_owned()),
        }];
        self.dependencies.clear();
        self.source_assignments = Some(vec![Claim {
            input_revision: 1,
            quote: source.to_owned(),
            occurrence: None,
            owner_index: Some(0),
            participant_indices: vec![0],
        }]);
        Ok(())
    }

    fn covers_single_order(&self, text: &str, body: usize) -> bool {
        let Some(claims) = self
            .source_assignments
            .as_ref()
            .filter(|c| (1..=4096).contains(&c.len()))
        else {
            return false;
        };
        let count = self.proposals.len();
        let mut stages = Vec::with_capacity(claims.len());
        let mut owners = BTreeSet::new();
        for claim in claims {
            let Some(owner) = claim.owner_index.filter(|&i| i < count) else {
                return false;
            };
            if claim.input_revision == 0 || !valid(&claim.quote) || !substantive(&claim.quote) {
                return false;
            }
            let Ok(span) = claim.locate(text) else {
                return false;
            };
            owners.insert(owner);
            stages.push(Stage {
                span,
                owner,
                source: claim,
            });
        }
        if owners.len() != count {
            return false;
        }
        stages.sort_unstable_by_key(|s| s.span.start);
        if stages
            .windows(2)
            .any(|pair| pair[0].span.end > pair[1].span.start)
        {
            return false;
        }
        let first = stages[0].span.start;
        let mut cursor = if text[..first].trim().is_empty() {
            0
        } else {
            body
        };
        if first < cursor || !text[stages.last().unwrap().span.end..].trim().is_empty() {
            return false;
        }
        let complete = cursor == 0
            && stages.iter().all(|s| s.source.input_revision == 1)
            && stages
                .windows(2)
                .all(|pair| text[pair[0].span.end..pair[1].span.start].trim().is_empty());
        let chain = self.local_chain(&stages, complete);
        let mut sentences = None;
        for stage in stages {
            let members = &stage.source.participant_indices;
            if !chain && !members.is_empty() && members != &[stage.owner] {
                return false;
            }
            let left = stage.span.start;
            if !text[cursor..left].trim().is_empty()
                && !(chain && cursor > body && continuation(text, cursor, left, &mut sentences))
            {
                return false;
            }
            cursor = stage.span.end;
        }
        true
    }

    fn local_chain(&self, stages: &[Stage<'_>], complete: bool) -> bool {
        let mut order: Vec<_> = stages.iter().map(|s| s.owner).collect();
        if complete {
            order.dedup();
        }
        if order.len() != self.proposals.len() {
            return false;
        }
        let edges: BTreeSet<_> = self
            .dependencies
            .iter()
            .map(|edge| (edge.upstream_index, edge.downstream_index))
            .collect();
        if edges != order.windows(2).map(|pair| (pair[0], pair[1])).collect() {
            return false;
        }
        let mut seen = BTreeSet::new();
        for stage in stages {
            seen.insert(stage.owner);
            let members = &stage.source.participant_indices;
            if !members.is_empty()
                && (!members.contains(&stage.owner)
                    || members.iter().collect::<BTreeSet<_>>().len() != members.len()
                    || members
                        .iter()
                        .any(|i| *i >= order.len() || !complete && !seen.contains(i)))
            {
                return false;
            }
        }
        true
    }
}
