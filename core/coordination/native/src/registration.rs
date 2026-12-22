//! The original user sentence is the only source of directory authority.
//! Quoted examples, other directories with the same prefix, and proposals
//! from the coordinator do not designate a writable directory.
use regex::Regex;
use std::{path::Path, sync::LazyLock};

#[derive(Debug, PartialEq, Eq)]
pub struct Directory {
    pub root: String,
    pub base: Option<String>,
    pub create: bool,
    pub standalone: bool,
}

const FOLDER: &str = r"(?:\u5de5\u4f5c\u533a|\u76ee\u5f55|\u6587\u4ef6\u5939)";
const MAKE: &str = r"(?:\u521b\u5efa|\u65b0\u5efa)(?:\u4e00\u4e2a)?(?:\u7a7a)?";
const OPERAND: &str = r#"(?:"[^"\r\n]+"|'[^'\r\n]+'|\x60[^\x60\r\n]+\x60|\u201c[^\u201d\r\n]+\u201d|[^\s"'<>|?!*\x60\u3002\uff01\uff0c\uff1b,;]+?)"#;

fn unquote(raw: &str) -> String {
    let mut chars = raw.chars();
    match (chars.next(), chars.next_back()) {
        (Some(a), Some(b))
            if a == b && matches!(a, '"' | '\'' | '\x60') || a == '\u{201c}' && b == '\u{201d}' =>
        {
            chars.collect()
        }
        _ => raw.into(),
    }
}

fn rules() -> &'static [(bool, Regex)] {
    static REGEX: LazyLock<Vec<(bool, Regex)>> = LazyLock::new(|| {
        let root = format!("(?P<root>{OPERAND})");
        let english = r"(?:workspace|directory|folder)(?:\s+(?:at|in|named))?\s+";
        let tail = format!(
            r"(?:\s*(?:relative to|under|\u76f8\u5bf9\u4e8e|\u57fa\u51c6\u76ee\u5f55)\s+(?P<base>{OPERAND}))?"
        );
        let continuation = concat!(
            r"(?P<more>(?:\s*(?:[,;]\s*|\.\s+|\s+)(?:and\s+then|and|then)\s+",
            r"|\s*[,;\uff0c\uff1b\u3002]\s*(?:\u7136\u540e|\u5e76\u4e14|\u5e76|\u518d|\u63a5\u7740)",
            r"|\s*[,;\uff0c\uff1b\u3002]\s*(?:build|implement|fix|inspect|review|check|test|update|add|create|write|develop)\b",
            r"|\s*[,;\uff0c\uff1b\u3002]\s*(?:\u5728|\u6838\u5bf9|\u5b9e\u73b0|\u5f00\u53d1|\u4fee\u590d|\u9a8c\u8bc1))\S*.+)?"
        );
        [
            (true,format!(r"(?:please\s+)?(?:create|make)\s+(?:(?:an?|the)\s+)?(?:new\s+)?(?:empty\s+)?{english}{root}")),
            (false,format!(r"(?:please\s+)?(?:register|use|open)\s+(?:(?:an?|the|existing)\s+)*{english}{root}")),
            (true,format!(r"(?:\u8bf7)?{MAKE}{FOLDER}\s*{root}")),
            (true,format!(r"(?:\u8bf7)?\u5728\s*{root}\s*{MAKE}{FOLDER}")),
            (false,format!(r"(?:\u8bf7)?(?:\u6ce8\u518c|\u4f7f\u7528|\u6253\u5f00){FOLDER}\s*{root}"))
        ].into_iter().map(|(create,rule)|(create,Regex::new(&format!("(?is)^{rule}{tail}{continuation}$")).unwrap())).collect()
    });
    &REGEX
}

pub fn instruction(input: &str) -> Option<Directory> {
    let text = input
        .trim()
        .trim_end_matches(['.', '!', '\u{3002}', '\u{ff01}'])
        .trim_end();
    for (create, regex) in rules() {
        let Some(m) = regex.captures(text) else {
            continue;
        };
        let root = unquote(&m["root"]);
        let base = m.name("base").map(|p| unquote(p.as_str()));
        let standalone = m.name("more").is_none();
        if !*create
            && base.is_none()
            && !Path::new(&root).is_absolute()
            && !root.contains(['/', '\\'])
            && !text.to_ascii_lowercase().contains("register")
            && !text.contains("\u{6ce8}\u{518c}")
        {
            return None;
        }
        return Some(Directory {
            root,
            base,
            create: *create,
            standalone,
        });
    }
    None
}

fn normal(raw: &str) -> String {
    if cfg!(windows) {
        raw.to_lowercase().replace('/', "\\")
    } else {
        raw.into()
    }
}

fn token(raw: &str) -> String {
    format!(
        r#"(?:["'\x60\u201c]?{}["'\x60\u201d]?)(?:$|[\s,;!?\u3002\uff0c\uff1b]|\.(?:$|\s))"#,
        regex::escape(&normal(raw))
    )
}

pub fn authorize(
    input: &str,
    root: &str,
    base: Option<&str>,
    create: bool,
) -> Result<(), &'static str> {
    if root.is_empty()
        || root.len() > 32767
        || base.is_some_and(|s| s.is_empty() || s.len() > 32767)
        || [root, base.unwrap_or_default()]
            .iter()
            .any(|s| s.contains(['\0', '\r', '\n']))
    {
        return Err("invalid_root");
    }
    let text = normal(input);
    static NEGATIVE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(concat!(
            r"(?i)\b(?:do\s+not|don't|must\s+not|never|except|without|exclude|avoid)\b|",
            r"\u4e0d\u8981|\u4e0d\u5f97|\u7981\u6b62|\u6392\u9664"
        ))
        .unwrap()
    });
    if let Some(rule) = instruction(input)
        && normal(&rule.root) == normal(root)
    {
        if rule.base.as_deref().map(normal) != base.map(normal) {
            return Err("base_not_in_user_input");
        }
        if (rule.create || !create) && (rule.standalone || !NEGATIVE.is_match(&text)) {
            return Ok(());
        }
    }
    let operand = token(root);
    if !Regex::new(&format!(r"(?:^|[^\w./\\:\-]){operand}")).is_ok_and(|r| r.is_match(&text)) {
        return Err("path_not_in_user_input");
    }
    if create {
        return Err("directory_creation_not_authorized");
    }
    if base.is_some() {
        return Err("base_not_in_user_input");
    }
    let placement = Regex::new(&format!(
        r"(?i)(?:\b(?:in|inside|within|under|at)\s+(?:the\s+)?(?:workspace\s+)?|\u5728\s*){operand}"
    ))
    .map_err(|_| "invalid_root")?;
    static DIRECT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
        r"(?i)^\s*(?:(?:please\s+)?(?:build|implement|fix|inspect|review|check|test|work|update)\b|(?:\u8bf7)?\u5728)"
    ).unwrap()
    });
    static QUOTE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
        r#"(?i)\b(?:example|for instance|sample|quote|quoted)\b|["'\x60\u201c\u300c:\uff1a]|\u4f8b\u5982|\u793a\u4f8b"#
    ).unwrap()
    });
    if !NEGATIVE.is_match(&text)
        && text.lines().any(|line| {
            DIRECT.is_match(line)
                && placement
                    .find(line)
                    .is_some_and(|m| !QUOTE.is_match(&line[..m.start()]))
        })
    {
        return Ok(());
    }
    Err("workspace_registration_not_authorized")
}

/// Detect a single existing workspace explicitly designated by a project
/// request. A folder name or an ambiguous list never implies registration.
pub fn placement(input: &str) -> Option<Directory> {
    static LOCATION: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(&format!(
        r"(?i)(?:\b(?:in|inside|within|under|at)\s+(?:the\s+)?(?:workspace\s+)?|\u5728\s*)(?P<path>{OPERAND})(?:$|[\s,;!?\u3002\uff0c\uff1b]|\.(?:$|\s))"
    )).unwrap()
    });
    let mut options = LOCATION.captures_iter(input).filter_map(|m| {
        let root = unquote(&m["path"]);
        (Path::new(&root).is_absolute() && authorize(input, &root, None, false).is_ok())
            .then_some(root)
    });
    let root = options.next()?;
    options.next().is_none().then_some(Directory {
        root,
        base: None,
        create: false,
        standalone: false,
    })
}
