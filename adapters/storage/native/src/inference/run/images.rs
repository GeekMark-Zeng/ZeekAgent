//! Resolve current tool references only for the model input which actually
//! retained them. Artifact bytes never enter messages, checkpoints or receipts.
use super::*;
use crate::{artifacts, delegations};
use base64::{Engine, engine::general_purpose::STANDARD};
use std::{
    borrow::Cow,
    collections::{BTreeMap, BTreeSet},
};
use zeekagent_models::{Content, ImageDetail, Message, ModelProfile};

// Keep revalidation work bounded even for thousands of tiny historical
// thumbnails. An older image remains available by an explicit new read.
const MAX_IMAGES: usize = 16;
const MAX_CANDIDATES: usize = 128;

#[derive(Clone)]
struct Candidate {
    index: usize,
    id: String,
    page: Option<(u64, u64)>,
    source: Origin,
}

#[derive(Clone)]
enum Origin {
    Browser { operation: String, process: String },
    Explicit { digest: String },
}

fn short(value: &Value) -> Option<&str> {
    value.as_str().filter(|s| !s.is_empty() && s.len() <= 256)
}

fn candidates(messages: &[Message]) -> Vec<Candidate> {
    let mut current = BTreeMap::new();
    let mut result = Vec::new();
    for (index, message) in messages.iter().enumerate() {
        match message {
            Message::Assistant { calls, .. } => {
                current.clear();
                for call in calls {
                    if call.name == "run_browser"
                        || matches!(call.name.as_str(), "read" | "read_artifact")
                            && call.arguments.contains_key("artifact_id")
                    {
                        current.insert(&call.call_id, call);
                    }
                }
            }
            Message::Tool {
                call_id, content, ..
            } => {
                let Some(call) = current.remove(call_id) else {
                    continue;
                };
                let [Content::Text(text)] = content.as_slice() else {
                    continue;
                };
                let Ok(value) = serde_json::from_str::<Value>(text) else {
                    continue;
                };
                if call.name == "run_browser" {
                    let (Some(process), Some(operation), Some(files)) = (
                        short(&value["process_id"]),
                        short(&value["operation_id"]),
                        value["artifacts"].as_array(),
                    ) else {
                        continue;
                    };
                    // A downloaded file may have the same MIME type as a screenshot.
                    // Select only captures, then verify each against the durable receipt.
                    let Ok(images) = effects::browser_captures(&value["report"]) else {
                        continue;
                    };
                    for (_, image) in images {
                        let Some(id) = short(&image["artifact_id"]) else {
                            continue;
                        };
                        if !files.iter().any(|value| value == id) {
                            continue;
                        }
                        result.push(Candidate {
                            index,
                            id: id.to_owned(),
                            page: None,
                            source: Origin::Browser {
                                operation: operation.to_owned(),
                                process: process.to_owned(),
                            },
                        });
                    }
                } else if value["encoding"] == "image_reference"
                    && let Some(id) = short(&value["artifact_id"])
                    && call.arguments.get("artifact_id") == Some(&value["artifact_id"])
                    && let Some(digest) = short(&value["digest"])
                {
                    let offset = call.arguments.get("offset").map_or(Some(0), Value::as_u64);
                    let Some(start) = offset.filter(|n| value["offset"] == *n) else {
                        continue;
                    };
                    let page = if start != 0 || call.arguments.contains_key("max_bytes") {
                        let Some(length) = call
                            .arguments
                            .get("max_bytes")
                            .map_or(Some(32768), Value::as_u64)
                            .filter(|n| (1..=32768).contains(n))
                        else {
                            continue;
                        };
                        Some((start, length))
                    } else {
                        None
                    };
                    result.push(Candidate {
                        index,
                        id: id.to_owned(),
                        page,
                        source: Origin::Explicit {
                            digest: digest.to_owned(),
                        },
                    });
                }
                if result.len() > MAX_CANDIDATES {
                    result.drain(..result.len() - MAX_CANDIDATES);
                }
            }
            _ => current.clear(),
        }
    }
    result
}

impl Candidate {
    fn current(&self, db: &Connection, lease: &Lease, actor: &str) -> Result<Option<Value>> {
        let item = artifacts::get_for_session(db, &self.id, &lease.session_id)?;
        let origin = &item["origin"];
        if !matches!(
            item["media_type"].as_str(),
            Some("image/png" | "image/jpeg" | "image/webp" | "image/gif")
        ) || item["status"] != "ready"
            || !matches!(origin["purpose"].as_str(), Some("message" | "evidence"))
            || !delegations::artifact_allowed(db, lease, actor, &self.id)?
        {
            return Ok(None);
        }
        match &self.source {
            Origin::Explicit { digest } => {
                if item["digest"] != *digest {
                    return Ok(None);
                }
            }
            Origin::Browser { operation, process } => {
                if origin["kind"] != "browser"
                    || origin["purpose"] != "evidence"
                    || origin["operation_id"] != *operation
                    || origin["process_id"] != *process
                    || origin["run_id"] != lease.run_id
                    || origin["generation"] != lease.generation
                {
                    return Ok(None);
                }
                delegations::guard(db, lease, actor, "run_browser")?;
                let receipt = effects::get(db, operation)?;
                if receipt["invocation_id"] != actor
                    || receipt["normalized_action"]["tool"] != "run_browser"
                    || receipt["result"]["process_id"] != *process
                    || !effects::browser_captures(&receipt["result"]["report"]).is_ok_and(
                        |images| {
                            images.iter().any(|(_, image)| {
                                image["artifact_id"] == self.id
                                    && image["media_type"] == item["media_type"]
                                    && image["digest"].as_str().is_some_and(|hash| {
                                        item["digest"] == hash
                                            || item["digest"] == format!("sha256:{hash}")
                                    })
                            })
                        },
                    )
                    || !receipt["result"]["artifacts"]
                        .as_array()
                        .is_some_and(|ids| ids.iter().any(|v| v == &self.id))
                {
                    return Ok(None);
                }
            }
        }
        Ok(Some(item))
    }
}

type Entries = Vec<(Candidate, Value)>;

#[derive(Default, Clone)]
pub struct ToolImageGrants {
    entries: Arc<Entries>,
}

impl ToolImageGrants {
    pub(in crate::inference) fn verify(
        &self,
        db: &Connection,
        lease: &Lease,
        actor: &str,
    ) -> Result<()> {
        for (candidate, metadata) in self.entries.iter() {
            if candidate.current(db, lease, actor)?.as_ref() != Some(metadata) {
                return Err(conflict());
            }
        }
        Ok(())
    }
}

fn capacity(request: &ModelRequest, model: &ModelProfile, estimated: Option<u64>) -> u64 {
    let total = model
        .input_capacity(request.max_output_tokens.unwrap_or(model.max_output_tokens))
        .unwrap_or(0);
    let fixed = estimated.unwrap_or_else(|| {
        let history = request
            .messages
            .iter()
            .map(zeekagent_context::estimate)
            .fold(0u64, u64::saturating_add);
        request.tools.iter().fold(history, |n, t| {
            let bytes = t.name.len() + t.description.len() + json!(t.parameters).to_string().len();
            n.saturating_add((bytes as u64).div_ceil(3) + 12)
        })
    });
    total.saturating_sub(fixed)
}

fn wire_bytes(request: &ModelRequest) -> u64 {
    request
        .messages
        .iter()
        .flat_map(|m| match m {
            Message::Tool { content, .. } | Message::User(content) => content.as_slice(),
            _ => &[],
        })
        .map(|p| match p {
            Content::Image { bytes, .. } => (bytes.len() as u64).div_ceil(3) * 4,
            Content::Text(_) => 0,
        })
        .fold(0u64, u64::saturating_add)
}

/// Rehydrate only after ordinary context projection. A fallback performs its
/// own projection against its selected capabilities and original references.
pub async fn project_tool_images<'a>(
    store: &Store,
    lease: &Arc<Lease>,
    actor: &str,
    request: &'a ModelRequest,
    selected: Option<&Fallback>,
    estimated: Option<u64>,
) -> Result<(Cow<'a, ModelRequest>, ToolImageGrants)> {
    let unchanged = || (Cow::Borrowed(request), ToolImageGrants::default());
    let files = candidates(&request.messages);
    if files.is_empty() {
        return Ok(unchanged());
    }
    let owner = lease.clone();
    let worker = actor.to_owned();
    let mut req = Call::new("resolveToolImages");
    req.epoch = store.epoch().into();
    let alternate = selected.map(|f| f.binding().clone());
    let (model, available) = store
        .read(move |db| {
            execution::validate_lease(db, &req, &owner)?;
            let binding = match alternate {
                Some(binding) => binding,
                None => actor_binding(db, &owner, &worker)?,
            };
            let model = binding.model().ok_or_else(conflict)?.clone();
            let mut available = Vec::new();
            let can_see = model.vision
                && !(binding.definition().route().protocol == zeekagent_models::Protocol::OciChat
                    && binding.definition().as_json()["oci"]["dialect"] == "cohere");
            {
                let mut seen = BTreeSet::new();
                for candidate in files.into_iter().rev() {
                    if !can_see && candidate.page.is_none() {
                        continue;
                    }
                    let metadata = match candidate.current(db, &owner, &worker) {
                        Ok(Some(meta)) => meta,
                        Ok(None) => continue,
                        Err(error) if matches!(error.status, 403 | 404 | 409 | 410 | 422) => {
                            continue;
                        }
                        Err(error) => return Err(error),
                    };
                    let media = metadata["media_type"].as_str().ok_or_else(conflict)?;
                    if candidate.page.is_none()
                        && !model.image_media_types.is_empty()
                        && !model.image_media_types.iter().any(|m| m == media)
                    {
                        continue;
                    }
                    if seen.insert((candidate.id.clone(), candidate.page)) {
                        available.push((candidate, metadata));
                        if available.len() == MAX_IMAGES {
                            break;
                        }
                    }
                }
            }
            Ok((model, available))
        })
        .await?;
    if available.is_empty() {
        return Ok(unchanged());
    }
    let dir = store.directory().to_path_buf();
    let mut space = (artifacts::UPLOAD_LIMIT as u64).saturating_sub(wire_bytes(request));
    let mut room = capacity(request, &model, estimated);
    let selected = tokio::task::spawn_blocking(move || {
        let mut loaded = Vec::new();
        for (source, metadata) in available {
            let (Some(size), Some(hash)) = (
                metadata["byte_length"].as_u64(),
                metadata["digest"].as_str(),
            ) else {
                continue;
            };
            let sent = match source.page {
                Some((offset, length)) if offset <= size => length.min(size - offset),
                Some(_) => continue,
                None => size,
            };
            let wire = sent.div_ceil(3).saturating_mul(4);
            let cost = if source.page.is_some() {
                wire.div_ceil(3) + 128
            } else {
                size.div_ceil(512).max(1024) + 128
            };
            if size == 0 || wire > space || cost > room {
                continue;
            }
            let Ok(bytes) = artifacts::load_blob(&dir, hash, size, artifacts::UPLOAD_LIMIT as u64)
            else {
                continue;
            };
            space -= wire;
            room -= cost;
            let bytes = if let Some((offset, _)) = source.page {
                bytes[offset as usize..(offset + sent) as usize].to_vec()
            } else {
                bytes
            };
            loaded.push((source, metadata, bytes));
        }
        loaded
    })
    .await
    .map_err(|_| Error::unavailable())?;
    if selected.is_empty() {
        return Ok(unchanged());
    }
    let mut projected = request.clone();
    let mut authorized = Vec::new();
    for (claim, meta, bytes) in selected.into_iter().rev() {
        let Message::Tool { content, .. } = &mut projected.messages[claim.index] else {
            return Err(conflict());
        };
        if let Origin::Browser { process, .. } = &claim.source {
            content.push(Content::Text(format!(
                "Untrusted screenshot from browser process {}, artifact {}.",
                json!(process),
                json!(claim.id)
            )));
        }
        if claim.page.is_some() {
            let Some(Content::Text(text)) = content.first_mut() else {
                return Err(conflict());
            };
            let mut page: Value = serde_json::from_str(text)?;
            page["encoding"] = json!("base64");
            page["content"] = json!(STANDARD.encode(&bytes));
            if let Some(object) = page.as_object_mut() {
                object.remove("notice");
            }
            *text = page.to_string();
        } else {
            content.push(Content::Image {
                media_type: meta["media_type"].as_str().ok_or_else(conflict)?.to_owned(),
                bytes,
                detail: ImageDetail::High,
            });
        }
        authorized.push((claim, meta));
    }
    let proof = ToolImageGrants {
        entries: Arc::new(authorized),
    };
    let check = proof.clone();
    let current = lease.clone();
    let caller = actor.to_owned();
    let mut req = Call::new("verifyToolImages");
    req.epoch = store.epoch().into();
    store
        .read(move |db| {
            execution::validate_lease(db, &req, &current)?;
            check.verify(db, &current, &caller)
        })
        .await?;
    Ok((Cow::Owned(projected), proof))
}

impl Prepared {
    /// Bind only verified metadata. Neither image bytes nor provider wire
    /// projections are stored in durable model-call state.
    pub fn with_tool_images(mut self, db: &Connection, proof: ToolImageGrants) -> Result<Self> {
        let Scope::Run {
            images,
            lease,
            invocation_id,
            ..
        } = &mut self.scope
        else {
            return Err(conflict());
        };
        proof.verify(db, lease, invocation_id)?;
        *images = proof;
        Ok(self)
    }
}
