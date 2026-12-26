//! Host-owned conversation routing. Only direct text from the current user
//! may authorize an action. History and quoted messages provide context only.
use super::{Invalid, Plan, valid};
use regex::Regex;
use serde::Deserialize;
use serde_json::Value;
use std::sync::LazyLock;

#[derive(Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields, tag = "kind")]
enum Intent {
    Reply {
        text: String,
    },
    Clarify {
        text: String,
    },
    Delegate {
        authorization: String,
        destination: Option<Destination>,
        plan: Value,
    },
}

#[derive(Copy, Clone, PartialEq, Eq, Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Destination {
    Current,
    New,
}

pub enum Action {
    Reply(String),
    Clarify(String),
    Delegate(Destination, Plan),
}

fn prose(text: &str) -> String {
    static QUOTED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r#"(?ms)^\s*>[^\r\n]*|(?:\x60{3}.*?\x60{3})|(?:\x60[^\x60]*\x60)|(?:"[^"]*")|"#,
            r"(?:\u201c[^\u201d]*\u201d)|(?:\u300c[^\u300d]*\u300d)"
        ))
        .unwrap()
    });
    QUOTED.replace_all(text, " ").into_owned()
}

pub fn discussion(input: &str) -> bool {
    static ONLY: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)^(?:hi|hey|hello|thanks|thank you|good (?:morning|evening)|\u4f60\u597d|\u60a8\u597d|",
        r"\u8c22\u8c22|(?:please )?(?:continue|go on|keep going)|(?:\u8bf7)?(?:\u7ee7\u7eed|\u63a5\u7740\u8bf4)\u5427?)",
        r"[\s!.?,\u3002\uff01\uff1f]*$|",
        r"\b(?:do not|don't|never)\s+(?:delegate|dispatch|create|open|start|act|implement|write|take any action)\b|",
        r"\b(?:discussion only|just discuss|only discuss)\b|(?:\u53ea|\u4ec5)(?:\u8ba8\u8bba|\u804a\u804a)|",
        r"(?:\u4e0d\u8981|\u4e0d\u7528|\u522b)(?:\u53e6\u5f00|\u65b0\u5efa|\u6d3e\u5de5|\u59d4\u6258|\u6307\u6d3e\u4efb\u52a1|\u52a8\u624b|\u5f00\u59cb\u6267\u884c)"
    )).unwrap()
    });
    let plain = prose(input);
    plain.trim().is_empty()
        || ONLY.is_match(plain.trim())
        || plain.trim_end().ends_with(['?', '\u{ff1f}'])
}

pub fn explicit(input: &str) -> Option<Destination> {
    static SEPARATE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)\b(?:a |another )?(?:new|separate|independent) (?:task|goal|objective)\b|",
        r"\u53e6\u5f00|\u65b0\u5efa(?:\u4e00\u4e2a)?(?:\u4efb\u52a1|\u76ee\u6807)|\u72ec\u7acb\u4efb\u52a1"
    )).unwrap()
    });
    static FOLLOW: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?i)\b(?:continue|follow up on|in|for|on|to)\s+(?:this|the (?:current|same|selected|original))\s+(?:task|goal)\b|",
        r"(?:\u7ee7\u7eed|\u8ddf\u8fdb|\u5728|\u52a0\u5230|\u5e76\u5165)(?:\u5f53\u524d|\u8fd9\u4e2a|\u539f)(?:\u4efb\u52a1|\u76ee\u6807)"
    )).unwrap()
    });
    let plain = prose(input);
    if discussion(input) || plain.trim_end().ends_with(['?', '\u{ff1f}']) {
        return None;
    }
    match (FOLLOW.is_match(&plain), SEPARATE.is_match(&plain)) {
        (true, false) => Some(Destination::Current),
        (false, true) => Some(Destination::New),
        _ => None,
    }
}

/// A formatting correction can ask for an omitted plan only after the same
/// authorization check as an otherwise complete delegation.
pub fn authorized_destination(
    text: &str,
    has_goal: bool,
    authorization: &str,
    destination: Option<Destination>,
) -> Result<Destination, Invalid> {
    let quote = authorization.trim();
    if !valid(quote)
        || discussion(text)
        || !text.contains(quote)
        || !prose(text).contains(prose(quote).trim())
        || !prose(quote).chars().any(char::is_alphanumeric)
    {
        return Err(Invalid::Owner);
    }
    let destination = explicit(text)
        .or(destination)
        .or_else(|| (!has_goal).then_some(Destination::New))
        .ok_or(Invalid::Owner)?;
    if destination == Destination::Current && !has_goal {
        return Err(Invalid::Owner);
    }
    Ok(destination)
}

pub fn route(text: &str, has_goal: bool, raw: Value, revision: u64) -> Result<Action, Invalid> {
    if raw.as_object().is_none_or(|envelope| envelope.len() != 1) {
        return Err(Invalid::Plan);
    }
    let intent: Intent =
        serde_json::from_value(raw["decision"].clone()).map_err(|_| Invalid::Plan)?;
    match intent {
        Intent::Reply { text } if valid(&text) => Ok(Action::Reply(text)),
        Intent::Clarify { text } if valid(&text) => Ok(Action::Clarify(text)),
        Intent::Delegate {
            authorization,
            destination,
            plan,
        } => {
            let destination = authorized_destination(text, has_goal, &authorization, destination)?;
            let rev = if destination == Destination::Current {
                revision
            } else {
                1
            };
            Ok(Action::Delegate(destination, Plan::from_draft(plan, rev)?))
        }
        _ => Err(Invalid::Plan),
    }
}
