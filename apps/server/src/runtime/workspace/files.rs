use super::*;
use native::{FileRead, Mutation, SearchQuery};

fn bad() -> native::Error {
    native::Error::Invalid("Invalid file operation arguments.")
}

pub(super) fn normalized(request: &Request) -> Value {
    let mut args = request.arguments.clone();
    // The native fingerprint binds the exact new bytes or edits. Keeping
    // them again in every operation snapshot needlessly duplicates secrets.
    if let Some(object) = args.as_object_mut() {
        for name in ["edits", "content"] {
            object.remove(name);
        }
    }
    args
}

pub(super) fn translate(
    request: &Request,
    path: &str,
    source_limit: Option<usize>,
) -> native::Result<native::Request> {
    let args = &request.arguments;
    let text = |key: &str| args[key].as_str().ok_or_else(bad);
    let number = |key: &str| args[key].as_u64().and_then(|n| usize::try_from(n).ok());
    let path = path.to_string();
    let expected = args["expected_digest"].as_str().map(str::to_owned);
    let binary = args["encoding"] == "base64";
    let op = match request.name.as_str() {
        "list_directory" => native::Request::Read {
            path,
            read: FileRead::Directory {
                limit: number("limit").unwrap_or(200),
            },
        },
        "read_file" => {
            let read = if binary {
                if number("start_line").is_some() || number("max_lines").is_some() {
                    return Err(bad());
                }
                FileRead::Bytes {
                    offset: number("offset").unwrap_or(0),
                    max_bytes: number("max_bytes").unwrap_or(32768),
                    expected_digest: expected,
                }
            } else {
                if number("offset").is_some() || number("max_bytes").is_some() {
                    return Err(bad());
                }
                FileRead::Text {
                    start_line: number("start_line").unwrap_or(1),
                    max_lines: number("max_lines"),
                }
            };
            native::Request::Read { path, read }
        }
        "write_file" | "edit_file" | "delete_file" => {
            let change = match request.name.as_str() {
                "write_file"
                    if args.get("source_path").is_some() || args.get("source_digest").is_some() =>
                {
                    if args.get("content").is_some()
                        || args.get("encoding").is_some_and(|v| v != "utf-8")
                    {
                        return Err(bad());
                    }
                    Mutation::Copy {
                        source_path: text("source_path")?.to_owned(),
                        source_digest: text("source_digest")?.to_owned(),
                        expected_digest: expected,
                        max_bytes: source_limit.ok_or(native::Error::FileScope)?,
                    }
                }
                "write_file" if binary => Mutation::base64(text("content")?, expected)?,
                "write_file" => Mutation::Write {
                    content: text("content")?.as_bytes().to_vec(),
                    expected_digest: expected,
                },
                "edit_file" => Mutation::Edit {
                    edits: serde_json::from_value(args["edits"].clone()).map_err(|_| bad())?,
                    expected_digest: expected.ok_or_else(bad)?,
                },
                _ => Mutation::Delete {
                    expected_digest: expected.ok_or_else(bad)?,
                },
            };
            native::Request::Mutate { path, change }
        }
        "search_files" | "search_content" => {
            let pattern = text("pattern")?.to_owned();
            let query = if request.name == "search_files" {
                SearchQuery::Files { pattern }
            } else {
                SearchQuery::Content {
                    pattern,
                    regex: args["regex"] == true,
                    case_sensitive: args["case_sensitive"] == true,
                }
            };
            native::Request::Search {
                path,
                query,
                limit: number("limit").unwrap_or(100),
            }
        }
        _ => return Err(bad()),
    };
    Ok(op)
}

impl Live {
    pub(super) fn save_intent(
        &self,
        change: &native::Change,
        before: Option<&[u8]>,
        after: Option<&[u8]>,
    ) -> Result<()> {
        if change.operation_id != self.operation {
            return Err(invalid());
        }
        let prepare = |bytes: &[u8]| {
            artifacts::prepare_output(
                &self.store,
                Owner::Run(&self.owner),
                &self.operation,
                &change.path,
                "application/octet-stream",
                bytes,
                4 * 1024 * 1024,
            )
        };
        let intent = effects::FileIntent {
            operation_id: self.operation.clone(),
            path: change.path.clone(),
            fingerprint: change.action_fingerprint,
            before: before.map(prepare).transpose()?,
            after: after.map(prepare).transpose()?,
            created_parents: change.created_parents.clone(),
            staging_path: change.staging_path.clone(),
        };
        if intent
            .before
            .as_ref()
            .map(artifacts::PreparedOutput::digest)
            != change.before_digest.as_deref()
            || intent.after.as_ref().map(artifacts::PreparedOutput::digest)
                != change.after_digest.as_deref()
        {
            return Err(invalid());
        }
        let owner = self.owner.clone();
        let req = call(&self.store, "saveMutationIntent");
        self.handle.block_on(
            self.store
                .write(move |db| effects::save_file_intent(db, &req, &owner, intent)),
        )
    }
}
