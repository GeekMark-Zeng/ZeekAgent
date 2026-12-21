//! Retain coordination preferences only on explicit instructions. Offsets are
//! Unicode scalar indices, matching historical Python message offsets.
pub struct Preference<'a> {
    pub content: &'a str,
    pub start: usize,
    pub end: usize,
}

fn delimiter<'a>(text: &'a str, punctuation: &[char]) -> Option<&'a str> {
    let text = text.trim_start();
    let first = text.chars().next()?;
    punctuation
        .contains(&first)
        .then(|| text[first.len_utf8()..].trim())
}

fn chinese(text: &str) -> Option<&str> {
    let consume = |s: &'static str| text.strip_prefix(s);
    let suffix = if let Some(rest) = consume("\u{4ee5}\u{540e}\u{534f}\u{8c03}\u{65f6}")
        .or_else(|| consume("\u{4eca}\u{540e}\u{534f}\u{8c03}\u{65f6}"))
    {
        let rest = rest
            .strip_prefix([',', '\u{ff0c}'])
            .unwrap_or(rest)
            .trim_start();
        rest.strip_prefix('\u{8bf7}')
            .unwrap_or(rest)
            .strip_prefix("\u{8bb0}\u{4f4f}")?
    } else {
        let rest = text
            .strip_prefix('\u{8bf7}')
            .unwrap_or(text)
            .strip_prefix("\u{8bb0}\u{4f4f}")?;
        let rest = rest.strip_prefix("\u{6211}\u{7684}").unwrap_or(rest);
        rest.strip_prefix("\u{957f}\u{671f}")
            .unwrap_or(rest)
            .strip_prefix("\u{534f}\u{8c03}\u{504f}\u{597d}")?
    };
    delimiter(suffix, &[':', '\u{ff1a}'])
}

fn english(text: &str) -> Option<&str> {
    fn token<'a>(text: &'a str, word: &str) -> Option<&'a str> {
        let first = text.get(..word.len())?;
        let rest = &text[word.len()..];
        (first.eq_ignore_ascii_case(word) && rest.starts_with(char::is_whitespace))
            .then(|| rest.trim_start())
    }
    let text = token(text, "please").unwrap_or(text);
    let rest = token(text, "remember")?;
    let alternatives = match token(rest, "this").or_else(|| token(rest, "my")) {
        Some(suffix) => (token(suffix, "coordination")?, "preference"),
        None => (token(token(rest, "for")?, "future")?, "coordination"),
    };
    let (tail, last) = alternatives;
    if !tail.get(..last.len())?.eq_ignore_ascii_case(last) {
        return None;
    }
    delimiter(&tail[last.len()..], &[':', ',', '-'])
}

pub fn explicit_preference(user_text: &str) -> Option<Preference<'_>> {
    let text = user_text.trim();
    if text.contains(['\n', '\r']) {
        return None;
    }
    let content = if text
        .get(..9)
        .is_some_and(|v| v.eq_ignore_ascii_case("/remember"))
    {
        let suffix = &text[9..];
        if suffix.starts_with(char::is_whitespace) {
            suffix.trim_start()
        } else {
            delimiter(suffix, &[':', '\u{ff1a}'])?
        }
    } else {
        english(text).or_else(|| chinese(text))?
    };
    if content.is_empty() {
        return None;
    }
    let start = user_text[..user_text.trim_end().len() - content.len()]
        .chars()
        .count();
    Some(Preference {
        content,
        start,
        end: start + content.chars().count(),
    })
}

const COMMON: &str = concat!(
    "a an the of in on to at by for from with and or is are be being been its it their this that ",
    "these those my our your you we i also as do does did please would could should will can ",
    "\u{8fd9}\u{4e2a} \u{90a3}\u{4e2a} \u{4e00}\u{4e2a} \u{6211}\u{4eec} \u{53ef}\u{4ee5} ",
    "\u{8bf7}\u{95ee} \u{9700}\u{8981} \u{4e00}\u{4e0b} \u{8fdb}\u{884c} \u{5982}\u{4f55} \u{600e}\u{4e48}"
);

/// Tokenization is shared with Studio search. Only quoted lexical terms
/// enter the FTS expression; no client can inject an operator.
pub fn retrieval_expression(terms: &[String], coordination: bool, all: bool) -> Option<String> {
    let filtered: Vec<_> = terms
        .iter()
        .filter(|term| {
            !term.is_empty()
                && (!coordination
                    || !COMMON.split_ascii_whitespace().any(|s| s == term.as_str())
                        && (terms.len() == 1
                            || term.chars().count() > 1
                            || term.chars().all(|v| v.is_numeric())
                            || matches!(term.as_str(), "c" | "r")))
        })
        .collect();
    if filtered.is_empty() {
        return None;
    }
    let first = if all {
        0
    } else {
        filtered.len().saturating_sub(128)
    };
    let quoted = filtered[first..]
        .iter()
        .map(|s| format!("\"{}\"", s.replace('"', "\"\"")))
        .collect::<Vec<_>>();
    Some(quoted.join(if all { " AND " } else { " OR " }))
}
