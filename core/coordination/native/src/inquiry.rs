//! A status question never acquires execution rights or modifies a planning
//! revision. Only whole, unambiguous questions take this path.
use regex::Regex;
use serde_json::Value;
use std::collections::BTreeSet;
use std::sync::LazyLock;

/// The receiving mandate must cover the complete set of approved duties.
pub fn covers_acceptance(mut approved: BTreeSet<String>, claims: &[Value]) -> bool {
    !approved.is_empty()
        && claims.len() == approved.len()
        && claims
            .iter()
            .all(|c| c["owner"] == true && c["id"].as_str().is_some_and(|id| approved.remove(id)))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Question {
    Status,
    Review,
}

pub fn classify(text: &str) -> Option<Question> {
    static PROGRESS: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"^(?:what(?:'s| is) (?:the |our |its )?(?:current )?(?:status|progress)(?: so far)?",
        r"|how (?:is|are) (?:it|we|things|(?:the |this )(?:task|project|work|objective)) (?:going|doing|progressing)",
        r"|any (?:progress|updates?)(?: so far)?|(?:status|progress) update",
        r"|(?:\x{8bf7}\x{95ee}|\x{770b}\x{4e00}\x{4e0b}|\x{67e5}\x{770b})?",
        r"(?:\x{76ee}\x{524d}|\x{73b0}\x{5728}|\x{5f53}\x{524d})?\x{7684}?",
        r"(?:\x{4efb}\x{52a1}|\x{5de5}\x{4f5c}|\x{9879}\x{76ee}|\x{76ee}\x{6807})?\x{7684}?",
        r"(?:\x{8fdb}\x{5ea6}|\x{8fdb}\x{5c55}|\x{72b6}\x{6001})(?:\x{5982}\x{4f55}|",
        r"\x{600e}\x{4e48}?\x{6837}|\x{662f}\x{4ec0}\x{4e48}|\x{5230}\x{54ea}\x{4e86})?)$",
    )).expect("whole progress question")
    });
    static REVIEW: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"^(?:what do the workspace reports say|(?:please )?(?:analy[sz]e|summari[sz]e|review) the ",
        r"workspace reports(?: and (?:recommend|suggest) next steps)?",
        r"|\x{8bf7}?(?:\x{6839}\x{636e})?\x{5de5}\x{4f5c}\x{533a}(?:\x{6c47}\x{62a5}|\x{62a5}\x{544a})",
        r"(?:\x{5206}\x{6790}\x{98ce}\x{9669}(?:\x{5e76}\x{5efa}\x{8bae}\x{4e0b}\x{4e00}\x{6b65})?",
        r"|\x{8bf4}\x{4e86}\x{4ec0}\x{4e48})|\x{8bf7}?(?:\x{5206}\x{6790}|\x{603b}\x{7ed3})",
        r"\x{5de5}\x{4f5c}\x{533a}(?:\x{6c47}\x{62a5}|\x{62a5}\x{544a}))$"
    )).expect("whole report question")
    });
    let norm = text
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase();
    let q = norm
        .trim_end_matches(['?', '!', '.', '\u{ff1f}', '\u{ff01}', '\u{3002}'])
        .trim_end();
    if q == "/status" || PROGRESS.is_match(q) {
        Some(Question::Status)
    } else if q == "/review" || q.starts_with("/review ") || REVIEW.is_match(q) {
        Some(Question::Review)
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn progress_is_local_only_for_whole_questions() {
        for q in [
            "/STATUS",
            "How are we doing?!",
            "what is the current status?",
            "\u{73b0}\u{5728}\u{8fdb}\u{5c55}\u{5982}\u{4f55}\u{ff1f}",
        ] {
            assert_eq!(classify(q), Some(Question::Status));
        }
        assert_eq!(classify("How are we doing? Update the contracts."), None);
    }
    #[test]
    fn review_requires_a_command_or_report_question() {
        for q in [
            "/review pending dependencies",
            "Summarise the workspace reports",
            "\u{5206}\u{6790}\u{5de5}\u{4f5c}\u{533a}\u{62a5}\u{544a}",
        ] {
            assert_eq!(classify(q), Some(Question::Review));
        }
        assert_eq!(classify("Review the code and report the errors."), None);
    }
}
