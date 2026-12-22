//! Only the user's original directive may authorize continuation. A planner
//! suggesting a session, a quoted example or an unqualified ID is not consent.
use regex::Regex;
use std::sync::LazyLock;

fn prose(input: &str) -> String {
    static QUOTED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r#"(?ims)^\s*>[^\n]*|^\s*(?:example|for instance|quote|\u4f8b\u5982|\u793a\u4f8b|\u6bd4\u5982)\s*[:\uff1a,][^\n]*|"#,
        r#"\x60{3}.*?\x60{3}|\x60[^\x60\n]*\x60|"[^"\n]*"|'[^'\n]*'|\u201c[^\u201d\n]*\u201d|\u300c[^\u300d\n]*\u300d"#
    )).unwrap()
    });
    QUOTED.replace_all(input, " ").into_owned()
}

pub fn existing(input: &str) -> bool {
    static DIRECTIVE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
       r"(?im)(?:^|[.!?;:,\u3002\uff01\uff1f\uff1b\uff1a\uff0c])[ \t]*(?:[-*][ \t]+|\d+[.)][ \t]+)?",
       r"(?:(?:and(?:[ \t]+then)?|then)[ \t]+|\u7136\u540e|\u5e76\u4e14|\u5e76|\u518d)?",
       r"(?:(?:please\s+|(?:can|could|would)\s+you\s+)?(?:continue|resume|pick\s+up|return\s+to|reopen)\s+",
       r"(?:(?:the|that|an?|our|my)\s+)?(?:(?:previous|last|earlier|existing|original|unfinished|prior|same)\s+",
       r"(?:[\w-]+\s+){0,3}?(?:work|task|session|thread|conversation|fix|investigation|report)\b",
       r"|(?:work|task|session)\s+from\s+(?:earlier|last\s+time)\b)|",
       r"(?:\u8bf7(?:\u5e2e\u6211)?|\u9ebb\u70e6)?[ \t]*(?:\u5728[^,:;\n\uff0c\u3002\uff1b]{1,256}?[ \t]*)?",
       r"(?:\u7ee7\u7eed|\u63a5\u7eed|\u63a5\u7740|\u6062\u590d|\u56de\u5230)[ \t]*",
       r"(?:\u4e0a\u6b21|\u4e0a\u4e00|\u4e4b\u524d|\u5148\u524d|\u539f\u6765|\u539f\u6709|",
       r"\u539f\u5148|\u5df2\u6709|\u73b0\u6709|\u521a\u624d|\u90a3\u4e2a|\u8fd9\u4e2a|\u539f\u4efb\u52a1))"
    )).unwrap()
    });
    DIRECTIVE.is_match(&prose(input))
}

pub fn references(text: &str) -> Vec<String> {
    static REFERENCE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
        r"(?im)(?:^|[.!?;\u3002\uff01\uff1f\uff1b])[ \t]*(?:[-*][ \t]+|\d+[.)][ \t]+)?",
        r"(?:(?:please\s+)?(?:continue|follow up on|resume|reopen|for|in|return to|use)\s+",
        r"(?:(?:the|that|existing|previous|original)\s+)?(?:(?:run|session|development|turn)\s+)?|",
        r"(?:\u8bf7)?(?:\u7ee7\u7eed|\u63a5\u7eed|\u6062\u590d|\u5728|\u7ed9)(?:\u4f1a\u8bdd|\u4efb\u52a1|\u6267\u884c)?\s*)",
        r"((?:run|session|turn|development)_[a-z0-9_]{8,128})\b"
    )).unwrap()
    });
    REFERENCE
        .captures_iter(&prose(text))
        .map(|c| c[1].to_owned())
        .collect()
}
