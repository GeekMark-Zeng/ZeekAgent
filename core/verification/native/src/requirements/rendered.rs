//! Turn explicit, user-visible requirements into additional checks. The
//! supplied passages, roles, user text and original bindings stay intact.
use super::{Criterion, DOC, Error, Kind, LazyLock, Regex, Requirements, Result, Viewport};
use super::{digest, instruction_text, json, requested, requests_ui};

static REQUEST: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:verify|exercise|check|test|validate|run|use)\b[^.!?;\n]{0,100}",
        r"\b(?:in|with|using|via|on)?\s*(?:(?:a|the)\s+)?(?:real|actual|live)\s+browser\b|",
        r"(?:\u4f7f\u7528|\u7528|\u901a\u8fc7|\u5728)(?:\u771f\u5b9e|\u5185\u7f6e)?",
        r"\u6d4f\u89c8\u5668.{0,60}?(?:\u9a8c\u6536|\u9a8c\u8bc1|\u6d4b\u8bd5|\u5b9e\u6d4b)"
    ))
    .unwrap()
});

static OPT_OUT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:no|without|never|do not|don't|skip|avoid)\s+",
        r"(?:(?:use|using|open|opening|run|running|launch|launching|a|the|real|actual)\s+)*browser\b|",
        r"(?:\u7981\u6b62|\u4e0d\u8981|\u65e0\u9700|\u4e0d\u7528)(?:\u6253\u5f00|\u8fd0\u884c|\u4f7f\u7528)?",
        r"(?:\u771f\u5b9e|\u5185\u7f6e)?\u6d4f\u89c8\u5668"
    )).unwrap()
});

pub(super) fn explicit_browser_run(text: &str) -> bool {
    requested(text, &REQUEST) && !OPT_OUT.is_match(text)
}

static DESKTOP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(?:desktop|wide screens?|wide viewports?)\b|\u684c\u9762|\u7535\u8111\u7aef|\u5bbd\u5c4f").unwrap()
});
static NARROW: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:narrow|mobile|phones?|smartphones?|small screens?|small viewports?)\b|",
        r"\u7a84\u5c4f|\u624b\u673a|\u79fb\u52a8\u7aef|\u5c0f\u5c4f"
    ))
    .unwrap()
});
static KEYS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:keyboard(?:[- ](?:controls?|navigation|access|shortcuts?|interaction|support))?|",
        r"hotkeys?|key bindings?)\b|\u952e\u76d8|\u5feb\u6377\u952e"
    )).unwrap()
});
static TOUCH: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\btouch[- ]?(?:screen|input|interaction|controls?|gestures?|taps?|support)\b|",
        r"\b(?:by|via|using|with|support) touch\b|\u89e6(?:\u5c4f|\u63a7|\u6478)"
    ))
    .unwrap()
});
static LOSS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:corrupt(?:ion|ed|ing)?|unreadable|damaged|broken|malformed)\b|",
        r"\u635f\u574f|\u7834\u574f|\u574f\u6863|\u65e0\u6cd5\u8bfb\u53d6"
    ))
    .unwrap()
});
static BACKUP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b(?:backups?|saved (?:data|state)|browser save|local storage|localstorage)\b|",
        r"\u5907\u4efd|\u5b58\u6863|\u672c\u5730\u5b58\u50a8"
    ))
    .unwrap()
});
static RESTORE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b(?:restore|restoring|recovery|recover|import (?:the |an? )?(?:original |saved )?backup)\b|\u6062\u590d|\u8fd8\u539f|\u5bfc\u5165(?:\u539f|\u5df2\u6709)?\u5907\u4efd").unwrap()
});

#[derive(Clone, Copy, Default)]
struct Views {
    desktop: bool,
    narrow: bool,
}

impl Views {
    fn read(text: &str) -> Self {
        Self {
            desktop: requested(text, &DESKTOP),
            narrow: requested(text, &NARROW),
        }
    }

    fn include(&mut self, other: Self) {
        self.desktop |= other.desktop;
        self.narrow |= other.narrow;
    }

    fn list(self) -> &'static [Viewport] {
        match (self.desktop, self.narrow) {
            (true, true) => &[Viewport::Desktop, Viewport::Narrow],
            (true, false) => &[Viewport::Desktop],
            (false, true) => &[Viewport::Narrow],
            _ => &[Viewport::Any],
        }
    }
}

// Prefer an explicit pairing such as "keyboard on desktop and touch on
// phones". A shared list such as "desktop and narrow with keyboard" still
// belongs to both. Never infer touch support solely from a phone viewport.
fn views_for(words: &str, control: &Regex, all: Views) -> Views {
    static PART: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)\s+(?:and|but|while|whereas)\s+|[,;\uff0c\uff1b\u3002]").unwrap()
    });
    let mut local = Views::default();
    for sentence in words.lines().filter(|s| requested(s, control)) {
        let parts = PART.split(sentence).collect::<Vec<_>>();
        let paired = parts
            .iter()
            .filter(|s| {
                let scope = Views::read(s);
                (scope.desktop || scope.narrow)
                    && (requested(s, &KEYS) || requested(s, &TOUCH) || requested(s, &RESTORE))
            })
            .count()
            > 1;
        if paired {
            for part in parts.iter().filter(|s| requested(s, control)) {
                local.include(Views::read(part));
            }
        } else {
            local.include(Views::read(sentence));
        }
    }
    if local.desktop || local.narrow {
        local
    } else {
        all
    }
}

fn check(kind: Kind, base: &str, viewport: Viewport) -> Criterion {
    let suffix = match viewport {
        Viewport::Any => "",
        Viewport::Desktop => " [Viewport: desktop, at least 768 CSS px.]",
        Viewport::Narrow => " [Viewport: narrow, at most 480 CSS px.]",
    };
    let requirement = format!("{base}{suffix}");
    let key = digest(&json!(["rendered-check/1", kind, viewport, requirement]));
    let id = format!("criterion:{}", &key[7..]);
    Criterion {
        id,
        requirement,
        kind,
        viewport,
        persistent: false,
    }
}

fn checks(user: &str, rendered: bool) -> Vec<Criterion> {
    let words = instruction_text(user);
    let all = Views::read(&words);
    let live = explicit_browser_run(&words);
    if words.is_empty()
        || OPT_OUT.is_match(&words)
        || !(live || requests_ui(user, None) || rendered && all.desktop && all.narrow)
    {
        return vec![];
    }
    let mut items = Vec::new();
    let mut add = |kind, base: &str, views: Views| {
        items.extend(
            views
                .list()
                .iter()
                .map(|&viewport| check(kind, base, viewport)),
        );
    };
    if requested(&words, &KEYS) {
        add(
            Kind::Keyboard,
            "Verify the result of a real keyboard action on the rendered page.",
            views_for(&words, &KEYS, all),
        );
    }
    if requested(&words, &TOUCH) {
        add(
            Kind::Touch,
            "Verify a native touch action and the resulting visible state.",
            views_for(&words, &TOUCH, all),
        );
    }
    if requested(&words, &LOSS) && requested(&words, &BACKUP) && requested(&words, &RESTORE) {
        add(
            Kind::BackupRestore,
            concat!(
                "Export a populated backup, corrupt saved data, confirm protection on reload, ",
                "restore the original backup and verify again after reopening."
            ),
            views_for(&words, &RESTORE, all),
        );
    }
    let instruction = "Verify the requested page outcome in a real browser.";
    if items.is_empty() && (live || all.desktop || all.narrow) {
        // Geometry still needs a real browser receipt in a device-only request.
        for &viewport in all.list() {
            items.push(check(Kind::Rendered, instruction, viewport));
        }
    }
    items
}

impl Requirements {
    /// Preview only the interaction types and views signalled by the request.
    /// The reviewer derives the actual checks again from the admitted input.
    pub fn browser_outline(input: &str) -> Vec<(Kind, Viewport)> {
        if !Self::requests_execution(input) || !requests_ui(input, None) {
            return Vec::new();
        }
        let Ok(parts) = super::portions(input) else {
            return Vec::new();
        };
        let executable = parts
            .iter()
            .filter(|(_, _, text)| !DOC.is_match(text))
            .map(|(_, _, text)| text.as_str())
            .collect::<Vec<_>>()
            .join("\n");
        checks(&executable, false)
            .into_iter()
            .map(|c| (c.kind, c.viewport))
            .collect()
    }
}

// Only owned executable passages can establish new obligations. File names,
// titles, configured hints and unassigned excerpts do not supply instructions.
pub(super) fn protect(plan: &mut Requirements, rendered: bool) -> Result<()> {
    let mut turns = std::collections::BTreeMap::<&str, Vec<&str>>::new();
    for passage in plan
        .passages
        .iter()
        .filter(|p| p.requires_execution && !DOC.is_match(&p.text))
    {
        turns
            .entry(&passage.input_id)
            .or_default()
            .push(&passage.text);
    }
    let obligations = turns
        .values()
        .flat_map(|parts| checks(&parts.join("\n"), rendered))
        .collect::<Vec<_>>();
    if !obligations.is_empty() {
        plan.requires_independent = true;
    }
    for check in obligations {
        if let Some(prior) = plan.criteria.iter().find(|c| c.id == check.id) {
            if *prior != check {
                return Err(Error::Plan);
            }
        } else {
            plan.criteria.push(check);
        }
    }
    Ok(())
}
