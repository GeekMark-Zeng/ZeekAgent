//! Exact byte identities survive pagination, BOM removal for display and ordered edits.

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::{Error, Result};

pub const MAX_FILE_BYTES: usize = 4 * 1024 * 1024;
const MAX_PAGE: usize = 64 * 1024;
const MAX_READ_LINES: usize = 2000;

pub(crate) fn digest(data: &[u8]) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(data)))
}

#[derive(Debug, Eq, PartialEq, Serialize)]
pub struct TextPage {
    pub path: String,
    pub digest: String,
    pub text: String,
    pub start_line: usize,
    pub total_lines: usize,
    pub next_line: Option<usize>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct TextEdit {
    pub old_text: String,
    pub new_text: String,
    #[serde(default)]
    pub replace_all: bool,
}

/// Match Python splitlines(keepends=True), including CR-only and Unicode boundaries.
/// Iterate without allocating an array for every line of a large file.
fn lines(mut text: &str) -> impl Iterator<Item = &str> {
    std::iter::from_fn(move || {
        if text.is_empty() {
            return None;
        }
        let mut end = text.len();
        for (position, character) in text.char_indices() {
            if matches!(
                character,
                '\r' | '\n' | '\u{b}' | '\u{c}' | '\u{1c}'
                    ..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'
            ) {
                end = position + character.len_utf8();
                if character == '\r' && text[end..].starts_with('\n') {
                    end += 1;
                }
                break;
            }
        }
        let (line, rest) = text.split_at(end);
        text = rest;
        Some(line)
    })
}

pub(crate) fn validate_range(start: usize, limit: Option<usize>) -> Result<()> {
    if start == 0 || limit.is_some_and(|n| !(1..=MAX_READ_LINES).contains(&n)) {
        return Err(Error::Invalid("Expected one-based text pagination."));
    }
    Ok(())
}

pub(crate) fn page(
    path: &str,
    bytes: &[u8],
    start: usize,
    limit: Option<usize>,
) -> Result<TextPage> {
    validate_range(start, limit)?;
    let text = std::str::from_utf8(bytes).map_err(|_| Error::Invalid("Expected UTF-8 text."))?;
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    if text.contains('\0') {
        return Err(Error::Invalid("Binary content cannot be returned as text."));
    }
    let mut total = 0;
    let mut count = 0;
    let mut fallback = None;
    let mut output = String::new();
    let mut full = false;
    for line in lines(text) {
        total += 1;
        if total < start || full {
            continue;
        }
        if count >= limit.unwrap_or(MAX_READ_LINES) || output.len() + line.len() > MAX_PAGE {
            if count == 0 {
                return Err(Error::FileLimit);
            }
            full = true;
            continue;
        }
        output.push_str(line);
        count += 1;
        if count == 200 {
            fallback = Some(output.len());
        }
    }
    if limit.is_none()
        && full
        && let Some(end) = fallback
    {
        output.truncate(end);
        count = 200;
    }
    let next = start.saturating_add(count);
    Ok(TextPage {
        path: path.to_owned(),
        digest: digest(bytes),
        text: output,
        start_line: start,
        total_lines: total,
        next_line: (next <= total).then_some(next),
    })
}

pub(crate) fn validate_edits(edits: &[TextEdit]) -> Result<()> {
    if !(1..=64).contains(&edits.len()) {
        return Err(Error::Invalid("Expected one to 64 exact edits."));
    }
    let mut count = 0usize;
    for edit in edits {
        let old = edit.old_text.chars().count();
        let new = edit.new_text.chars().count();
        if old == 0 || old > MAX_FILE_BYTES || new > MAX_FILE_BYTES {
            return Err(Error::Invalid("Invalid edit size."));
        }
        count += old + new;
        if count > MAX_FILE_BYTES * 2 {
            return Err(Error::FileLimit);
        }
    }
    Ok(())
}

pub(crate) fn apply(original: &[u8], edits: &[TextEdit]) -> Result<Vec<u8>> {
    let mut text = std::str::from_utf8(original)
        .map_err(|_| Error::Invalid("Editing requires UTF-8 text."))?
        .to_owned();
    for (i, edit) in edits.iter().enumerate() {
        let count = text.matches(&edit.old_text).count();
        if count == 0 || (count > 1 && !edit.replace_all) {
            return Err(Error::EditConflict {
                index: i + 1,
                matches: count,
            });
        }
        let remaining = text.len() - count * edit.old_text.len();
        if count.saturating_mul(edit.new_text.len()) > MAX_FILE_BYTES.saturating_sub(remaining) {
            return Err(Error::FileLimit);
        }
        text = text.replace(&edit.old_text, &edit.new_text);
    }
    Ok(text.into_bytes())
}
