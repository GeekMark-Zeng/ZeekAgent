//! Streaming HTML tokenization without DOM construction, link retrieval or script execution.
use super::*;
use html5ever::tokenizer::{
    BufferQueue, StartTag, Token, TokenSink, TokenSinkResult, Tokenizer, states::RawKind,
};
use std::cell::{Cell, RefCell};

#[derive(Default)]
struct Extract {
    output: RefCell<String>,
    skip: Cell<usize>,
}

impl TokenSink for Extract {
    type Handle = ();
    fn process_token(&self, token: Token, _: u64) -> TokenSinkResult<()> {
        match token {
            Token::TagToken(tag) => {
                let start = tag.kind == StartTag;
                match tag.name.as_ref() {
                    name @ ("script" | "style" | "template" | "noscript") => {
                        if start {
                            self.skip.set(self.skip.get() + 1);
                            if name == "script" {
                                return TokenSinkResult::RawData(RawKind::ScriptData);
                            }
                            if name == "style" {
                                return TokenSinkResult::RawData(RawKind::Rawtext);
                            }
                        } else {
                            self.skip.set(self.skip.get().saturating_sub(1));
                        }
                    }
                    "br" | "p" | "div" | "li" | "h1" | "h2" | "h3" | "pre" | "tr"
                        if self.skip.get() == 0 =>
                    {
                        self.output.borrow_mut().push('\n')
                    }
                    _ => {}
                }
            }
            Token::CharacterTokens(v) if self.skip.get() == 0 => {
                self.output.borrow_mut().push_str(&v)
            }
            _ => {}
        }
        TokenSinkResult::Continue
    }
}

fn readable(bytes: &[u8], media: &str, encoding: &str) -> Option<String> {
    let html = matches!(media, "text/html" | "application/xhtml+xml");
    if !html
        && !media.starts_with("text/")
        && !matches!(media, "application/json" | "application/xml")
    {
        return None;
    }
    let encoder =
        encoding_rs::Encoding::for_label(encoding.as_bytes()).unwrap_or(encoding_rs::UTF_8);
    let (source, _, _) = encoder.decode(bytes);
    if !html {
        return Some(source.into_owned());
    }
    let tokenizer = Tokenizer::new(Extract::default(), Default::default());
    let queue = BufferQueue::default();
    queue.push_back(source.as_ref().into());
    let _ = tokenizer.feed(&queue);
    tokenizer.end();
    let text = tokenizer.sink.output.into_inner();
    Some(
        text.lines()
            .map(str::trim)
            .filter(|l| !l.is_empty())
            .collect::<Vec<_>>()
            .join("\n"),
    )
}

pub(super) fn fetch(plan: &Prepared, headers: &str, bytes: Vec<u8>) -> Result<Response> {
    let mut parts = headers.split(';');
    let raw = parts.next().unwrap_or_default().trim();
    let media = if raw.len() <= 127
        && raw
            .split_once('/')
            .is_some_and(|(a, b)| !a.is_empty() && !b.is_empty())
        && raw
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"+-_.!$/^".contains(&c))
    {
        raw.to_ascii_lowercase()
    } else {
        "application/octet-stream".into()
    };
    let encoding = parts
        .filter_map(|v| v.trim().split_once('='))
        .find(|(k, _)| k.trim().eq_ignore_ascii_case("charset"))
        .map(|(_, v)| v.trim().trim_matches('"'))
        .unwrap_or_default();
    let mut result = json!({"url":plan.url.as_str(),"status_code":200,"source_media_type":media,"text":null,
        "truncated":false});
    let file = if let Some(text) = readable(&bytes, &media, encoding) {
        let mut chars = text.chars();
        let preview = chars
            .by_ref()
            .take(plan.limits.preview_chars)
            .collect::<String>();
        result["truncated"] = json!(chars.next().is_some());
        result["text"] = json!(preview);
        Artifact {
            name: "page.txt",
            media: "text/plain".into(),
            bytes: text.into_bytes(),
        }
    } else {
        Artifact {
            name: "page.bin",
            media,
            bytes,
        }
    };
    Ok(Response {
        value: result,
        file: Some(file),
    })
}
