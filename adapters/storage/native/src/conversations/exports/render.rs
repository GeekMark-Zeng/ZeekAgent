use super::{limit, too_large};
use crate::{Error, Result, artifacts, conversations::nonempty};
use rusqlite::Connection;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{Cursor, Write},
    path::Path,
};

pub(super) struct File {
    pub(super) name: &'static str,
    pub(super) media_type: &'static str,
    pub(super) bytes: Vec<u8>,
}

fn escaped(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#39;")
}

fn literal(text: &str, html: bool) -> String {
    if html {
        return format!("<pre>{}</pre>", escaped(text));
    }
    let mut longest = 2usize;
    let mut current = 0;
    for ch in text.chars() {
        if ch == '`' {
            current += 1;
            longest = longest.max(current);
        } else {
            current = 0;
        }
    }
    let mark = "`".repeat(longest + 1);
    format!("{mark}text\n{text}\n{mark}")
}

fn render(data: &Value, links: &BTreeMap<String, String>, max: u64) -> Result<File> {
    let document = &data["document"];
    let format = nonempty(&data["options"], "format")?;
    if format == "json" {
        let mut output = document.clone();
        output["attachment_links"] = json!(links);
        let bytes = serde_json::to_vec_pretty(&output)?;
        if bytes.len() as u64 > max {
            return Err(too_large());
        }
        return Ok(File {
            name: "conversation.json",
            media_type: "application/json",
            bytes,
        });
    }
    let html = format == "html";
    let title = document["session"]["title"].as_str().unwrap_or_default();
    let time = nonempty(document, "captured_at")?;
    let mut text = if html {
        format!(
            r#"<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'">
<title>{0}</title><style>body{{max-width:56rem;margin:3rem auto;padding:0 1rem;font:16px system-ui}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f5f6;padding:1rem}}
img{{max-width:100%}}section{{margin:2rem 0}}</style></head><body>
<h1>{0}</h1><p>Captured {1}</p>"#,
            escaped(title),
            escaped(time)
        )
    } else {
        format!(
            "# Conversation export\n\n{}\n\nCaptured {time}",
            literal(title, false)
        )
    };
    for message in document["messages"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        let role = nonempty(message, "role")?;
        let status = nonempty(message, "status")?;
        if !role
            .bytes()
            .chain(status.bytes())
            .all(|c| c.is_ascii_alphanumeric() || c == b'_')
        {
            return Err(Error::unavailable());
        }
        if html {
            text.push_str(&format!("<section><h2>{role} ({status})</h2>"));
        } else {
            text.push_str(&format!("\n\n## {role} ({status})\n"));
        }
        for block in message["content_blocks"]
            .as_array()
            .ok_or_else(Error::unavailable)?
        {
            let content = match block["type"].as_str() {
                // Historical provider blocks can have inline metadata without
                // a linked file. Do not expose that metadata as a download.
                Some(kind @ ("artifact" | "image")) if block["artifact_id"].is_null() => {
                    let label = if kind == "image" { "Image" } else { "Artifact" };
                    literal(&format!("{label} omitted: unavailable"), html)
                }
                Some("artifact" | "image") => {
                    let id = nonempty(block, "artifact_id")?;
                    let image = block["type"] == "image";
                    match links.get(id) {
                        Some(link) if html && image => {
                            format!("<img src=\"{link}\" alt=\"Image\">")
                        }
                        Some(link) if html => format!("<a href=\"{link}\">Artifact</a>"),
                        Some(link) if image => format!("![Image]({link})"),
                        Some(link) => format!("[Artifact]({link})"),
                        None => literal(&format!("Attachment omitted ({id})"), html),
                    }
                }
                Some("tool_call" | "tool_result") => literal(
                    &serde_json::to_string_pretty(&json!({
                    "tool_name":block["tool_name"],"tool_call_id":block["tool_call_id"],
                    "text":block["text"],"data":block["data"]}))?,
                    html,
                ),
                _ => literal(block["text"].as_str().unwrap_or_default(), html),
            };
            text.push_str("\n\n");
            text.push_str(&content);
            if text.len() as u64 > max {
                return Err(too_large());
            }
        }
        if html {
            text.push_str("</section>");
        }
    }
    for (key, name) in [
        ("subagent_summaries", "Subagent summaries"),
        ("invocations", "Invocations"),
        ("attempts", "Attempts"),
        ("operations", "Operations"),
    ] {
        if document[key].as_array().is_some_and(|v| !v.is_empty()) {
            if html {
                text.push_str(&format!("<h2>{name}</h2>"));
            } else {
                text.push_str(&format!("\n\n## {name}\n\n"));
            }
            text.push_str(&literal(
                &serde_json::to_string_pretty(&document[key])?,
                html,
            ));
        }
    }
    if html {
        text.push_str("</body></html>");
    }
    if text.len() as u64 > max {
        return Err(too_large());
    }
    Ok(File {
        name: if html {
            "conversation.html"
        } else {
            "conversation.md"
        },
        media_type: if html { "text/html" } else { "text/markdown" },
        bytes: text.into_bytes(),
    })
}

pub(in crate::conversations) fn archive(
    files: BTreeMap<String, Vec<u8>>,
    max: u64,
) -> Result<Vec<u8>> {
    package(files, &BTreeSet::new(), max)
}

pub(in crate::conversations) fn package(
    files: BTreeMap<String, Vec<u8>>,
    executable: &BTreeSet<String>,
    max: u64,
) -> Result<Vec<u8>> {
    let mut zip = zip::ZipWriter::new(Cursor::new(Vec::new()));
    let options = zip::write::SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated)
        .last_modified_time(zip::DateTime::default())
        .unix_permissions(0o644);
    let mut remaining = max;
    for (name, data) in files {
        remaining = remaining
            .checked_sub(data.len() as u64)
            .ok_or_else(too_large)?;
        let mode = if executable.contains(&name) {
            options.unix_permissions(0o755)
        } else {
            options
        };
        zip.start_file(name, mode)
            .map_err(|_| Error::unavailable())?;
        zip.write_all(&data).map_err(|_| Error::unavailable())?;
    }
    let bytes = zip.finish().map_err(|_| Error::unavailable())?.into_inner();
    if bytes.len() as u64 > max {
        return Err(too_large());
    }
    Ok(bytes)
}

pub(super) fn bundle(root: &Path, data: &Value, max: u64) -> Result<File> {
    let options = &data["options"];
    let mut links = BTreeMap::new();
    if options["include_images"] != true && options["include_artifacts"] != true {
        return render(data, &links, max);
    }
    let mut files = BTreeMap::new();
    let mut items = Vec::new();
    let mut remaining = max;
    for asset in data["artifacts"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        let hash = nonempty(asset, "digest")?;
        let size = asset["byte_length"]
            .as_u64()
            .ok_or_else(Error::unavailable)?;
        remaining = remaining.checked_sub(size).ok_or_else(too_large)?;
        let bytes = artifacts::load_blob(root, hash, size, max)?;
        let path = format!("attachments/{}", &hash[7..]);
        files.insert(path.clone(), bytes);
        links.insert(nonempty(asset, "id")?.to_owned(), path.clone());
        let mut item = asset.clone();
        item["bundle_path"] = json!(path);
        items.push(item);
    }
    let transcript = render(data, &links, max)?;
    files.insert("manifest.json".into(),serde_json::to_vec_pretty(&json!({"schema_version":"1.0",
        "document":transcript.name,"artifacts":items,"excluded_artifact_ids":data["excluded_artifact_ids"]}))?);
    files.insert(transcript.name.to_owned(), transcript.bytes);
    Ok(File {
        name: "conversation.zip",
        media_type: "application/zip",
        bytes: archive(files, max)?,
    })
}

pub(super) fn share(db: &Connection, data: &mut Value) -> Result<Value> {
    let path = db
        .path()
        .map(Path::new)
        .and_then(Path::parent)
        .ok_or_else(Error::unavailable)?;
    let limits = &data["limits"];
    let max = limit(limits, "gist_file_bytes")?;
    let total = limit(limits, "gist_total_bytes")?;
    let mut left = total;
    let mut links = BTreeMap::new();
    let mut files = BTreeMap::new();
    let mut omitted = data["excluded_artifact_ids"]
        .as_array()
        .ok_or_else(Error::unavailable)?
        .clone();
    for item in data["artifacts"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        if nonempty(item, "media_type")?.starts_with("image/") {
            omitted.push(item["id"].clone());
            continue;
        }
        let hash = nonempty(item, "digest")?;
        let size = item["byte_length"]
            .as_u64()
            .ok_or_else(Error::unavailable)?;
        let bytes = artifacts::load_blob(path, hash, size, limit(limits, "max_bytes")?)?;
        let Some(text) = String::from_utf8(bytes)
            .ok()
            .filter(|t| t.chars().all(|c| c >= ' ' || "\r\n\t".contains(c)))
        else {
            omitted.push(item["id"].clone());
            continue;
        };
        if text.len() as u64 > max {
            return Err(too_large());
        }
        let name = format!("artifact-{}.txt", &hash[7..]);
        if files.insert(name.clone(), text).is_none() {
            left = left.checked_sub(size).ok_or_else(too_large)?;
        }
        links.insert(nonempty(item, "id")?.to_owned(), name);
    }
    let doc = render(data, &links, max.min(left))?;
    let mut result = vec![
        json!({"name":doc.name,"content":String::from_utf8(doc.bytes).map_err(|_|Error::unavailable())?}),
    ];
    for (name, text) in files {
        result.push(json!({"name":name,"content":text}));
    }
    omitted.sort_by(|a, b| a.as_str().cmp(&b.as_str()));
    omitted.dedup();
    data["excluded_artifact_ids"] = Value::Array(omitted);
    Ok(Value::Array(result))
}
