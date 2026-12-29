//! One authorization-bound model view per execution. History is never
//! reconstructed from a global text search or from another caller's transcript.
use super::*;
mod reuse;
use crate::{Store, artifacts};
pub use reuse::Proposal;
use rusqlite::OptionalExtension;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use zeekagent_context::{Owner as ContextOwner, Source, State, View};
use zeekagent_models::{
    Content, ImageDetail, Message, ModelProfile, ToolCall, client::Continuation,
};
use zeroize::Zeroizing;

pub(super) fn profile_key(db: &Connection) -> Result<Zeroizing<[u8; 32]>> {
    let key = db.query_row(
        "SELECT signing_key FROM native_profile WHERE id=1",
        [],
        |r| r.get::<_, [u8; 32]>(0),
    )?;
    Ok(Zeroizing::new(key))
}

pub struct WorkingView {
    prefix: Option<reuse::Prefix>,
    pub reused_groups: usize,
    pub history_build_us: u64,
    pub view: View,
    pub(crate) summary_digest: Option<String>,
    continuations: Vec<(String, [u8; 32], Continuation)>,
    pub pending: Vec<ToolCall>,
    pub input: Vec<String>,
    pub latest_user: Option<Value>,
}

impl WorkingView {
    pub fn into_cache(mut self) -> Option<Self> {
        self.prefix.as_ref()?;
        self.continuations.clear();
        Some(self)
    }

    /// Compression may remove an entire issued exchange. Its opaque state must not
    /// constrain the surviving messages or be routed to a different leaf model.
    pub fn continuations(&self, source_ids: &[String], binding: &Binding) -> Vec<&Continuation> {
        if self.continuations.is_empty() {
            return vec![];
        }
        let selected = source_ids.iter().collect::<BTreeSet<_>>();
        self.continuations
            .iter()
            .filter_map(|(id, issuer, value)| {
                (*issuer == binding.fingerprint() && selected.contains(id)).then_some(value)
            })
            .collect()
    }
}

#[derive(Default)]
struct Images {
    metadata: BTreeMap<(String, usize), Value>,
    wire_bytes: u64,
}

impl Images {
    fn stage(
        &mut self,
        model: &ModelProfile,
        source: &str,
        index: usize,
        block: &Value,
        meta: Value,
    ) -> Result<Content> {
        let media = meta["media_type"].as_str().ok_or_else(conflict)?;
        if !model.vision
            || !matches!(
                media,
                "image/png" | "image/jpeg" | "image/webp" | "image/gif"
            )
            || !model.image_media_types.is_empty()
                && !model.image_media_types.iter().any(|t| t == media)
        {
            return Err(Error::new(
                422,
                "model_capability_unsupported",
                "The selected model does not accept this image.",
            ));
        }
        let detail = match block["data"].get("detail") {
            None => ImageDetail::Auto,
            Some(value) => match value.as_str() {
                Some("auto") => ImageDetail::Auto,
                Some("high") => ImageDetail::High,
                Some("low") => ImageDetail::Low,
                _ => return Err(conflict()),
            },
        };
        let size = meta["byte_length"]
            .as_u64()
            .filter(|size| *size > 0)
            .ok_or_else(conflict)?;
        self.wire_bytes = self
            .wire_bytes
            .saturating_add(size.div_ceil(3).saturating_mul(4));
        if self.wire_bytes > artifacts::UPLOAD_LIMIT as u64 {
            return Err(Error::new(
                413,
                "payload_too_large",
                "The encoded images exceed the projection limit.",
            ));
        }
        let media_type = media.to_owned();
        if self
            .metadata
            .insert((source.to_owned(), index), meta)
            .is_some()
        {
            return Err(conflict());
        }
        // Private placeholder. A View cannot be constructed until all images are verified.
        Ok(Content::Image {
            media_type,
            bytes: vec![],
            detail,
        })
    }

    fn hydrate(&self, dir: &Path, groups: &mut [(Vec<Source>, bool)]) -> Result<()> {
        let mut loaded = 0;
        for source in groups.iter_mut().flat_map(|(items, _)| items.iter_mut()) {
            if let Message::User(content) = &mut source.message {
                for (index, part) in content.iter_mut().enumerate() {
                    if let Content::Image { bytes, .. } = part {
                        let meta = self
                            .metadata
                            .get(&(source.message_id.clone(), index))
                            .ok_or_else(conflict)?;
                        *bytes = artifacts::load_blob(
                            dir,
                            meta["digest"].as_str().ok_or_else(conflict)?,
                            meta["byte_length"].as_u64().ok_or_else(conflict)?,
                            artifacts::UPLOAD_LIMIT as u64,
                        )?;
                        loaded += 1;
                    }
                }
            }
        }
        if loaded != self.metadata.len() {
            return Err(conflict());
        }
        Ok(())
    }
}

struct Plan {
    owner: ContextOwner,
    history: WorkingView,
    groups: Vec<(Vec<Source>, bool)>,
    images: Images,
    summaries: crate::context::summaries::Plan,
}

impl Plan {
    fn finish(mut self) -> Result<WorkingView> {
        for (items, editable) in self.groups {
            self.summaries
                .attach_before(&mut self.history.view, &items)?;
            self.history
                .view
                .add(items, editable)
                .map_err(|_| conflict())?;
        }
        self.summaries.attach_before(&mut self.history.view, &[])?;
        Ok(self.history)
    }
}

fn resume(
    db: &Connection,
    lease: &Lease,
    binding: &Binding,
    attempt: &str,
    calls: &[ToolCall],
) -> Result<Option<([u8; 32], Continuation)>> {
    let record=db.prepare_cached(
        "SELECT c.operation_id,c.generation,c.sealed,json_extract(a.snapshot_json,'$.model_ref'),
                  json_extract(o.snapshot_json,'$.target.binding_digest') FROM zeek_provider_continuations c
         JOIN zeek_operations o ON o.id=c.operation_id AND o.run_id=c.run_id
         JOIN zeek_attempts a ON a.id=c.attempt_id AND a.invocation_id=json_extract(o.snapshot_json,'$.invocation_id')
         WHERE c.attempt_id=? AND c.run_id=? AND c.generation=o.generation AND o.status='succeeded'
           AND a.run_id=c.run_id AND a.status='succeeded' AND a.kind='model'
           AND json_extract(a.snapshot_json,'$.model_ref')=json_extract(o.snapshot_json,'$.normalized_action.model_ref')"
    )?.query_row([attempt,&lease.run_id],|r|Ok((r.get::<_,String>(0)?,r.get::<_,u64>(1)?,r.get::<_,Vec<u8>>(2)?,
        r.get::<_,String>(3)?,r.get::<_,String>(4)?)))
        .optional()?;
    let Some((id, generation, ciphertext, name, digest)) = record else {
        return Ok(None);
    };
    let alternate;
    let issuer = if binding.model_ref().as_deref() == Some(name.as_str()) {
        binding
    } else {
        alternate = run::issuer(db, lease, &name)?;
        &alternate
    };
    if digest != format!("sha256:{}", hex::encode(issuer.fingerprint())) {
        return Err(conflict());
    }
    let issued = Invocation {
        operation_id: id,
        generation,
        session_id: Some(lease.session_id.clone()),
        workspace_id: lease.workspace_id.clone(),
    };
    let key = profile_key(db)?;
    Ok(Some((
        issuer.fingerprint(),
        Continuation::unseal_from_checkpoint(issuer, &issued, calls, &key, &ciphertext)
            .map_err(|_| conflict())?,
    )))
}

/// Bind the secondary actor to its own provider and visible artifacts. A read
/// grant affects only clipping. The actual artifact tool checks it again.
pub async fn actor_view(
    store: &Store,
    lease: Arc<Lease>,
    actor: &str,
    mut request: zeekagent_models::ModelRequest,
) -> Result<(
    zeekagent_models::ModelRequest,
    zeekagent_context::ActorProjection,
)> {
    let mut req = Call::new("projectActorContext");
    req.epoch = store.epoch().into();
    let actor = actor.to_owned();
    store
        .read(move |db| {
            execution::validate_lease(db, &req, &lease)?;
            crate::delegations::verify_model(db, &lease, &actor)?;
            let binding = run::actor_binding(db, &lease, &actor)?;
            let can_read = request.tools.iter().any(|t| t.name == "read_artifact");
            let context = &lease.configuration["context"];
            let projected = zeekagent_context::project_actor(
                &mut request,
                binding.model().ok_or_else(conflict)?,
                context["automatic_compression"] == true,
                zeekagent_context::preview_chars(context),
                |id| {
                    can_read
                        && crate::delegations::artifact_allowed(db, &lease, &actor, id)
                            .unwrap_or(false)
                },
            )
            .map_err(|err| match err {
                zeekagent_context::Error::Capacity => Error::new(
                    422,
                    "payload_too_large",
                    "The actor's protected exchanges cannot fit its model context.",
                ),
                _ => conflict(),
            })?;
            Ok((request, projected))
        })
        .await
}

/// Isolated reviewer and child exchanges have no main-session messages.
/// Rehydrate only signatures owned by the matching ordered calls of this actor.
pub fn actor_continuations(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
    turns: &[Vec<ToolCall>],
    retained: &[bool],
) -> Result<Vec<Continuation>> {
    execution::validate_lease(db, req, lease)?;
    let binding = run::actor_binding(db, lease, invocation)?;
    let mut stmt=db.prepare_cached("SELECT t.id, c.attempt_id IS NOT NULL
        FROM zeek_attempts t JOIN zeek_invocations i ON i.id=t.invocation_id AND i.run_id=t.run_id
        LEFT JOIN zeek_provider_continuations c ON c.attempt_id=t.id
        WHERE t.run_id=? AND i.id=? AND i.generation=? AND i.status='running' AND i.parent_id IS NOT NULL
          AND t.status='succeeded' AND t.kind='model' ORDER BY t.ordinal")?;
    let mut rows = stmt.query(params![lease.run_id, invocation, lease.generation])?;
    let mut output = Vec::new();
    let mut index = 0;
    while let Some(row) = rows.next()? {
        if row.get::<_, bool>(1)? && *retained.get(index).ok_or_else(conflict)? {
            let calls = turns.get(index).ok_or_else(conflict)?;
            let id: String = row.get(0)?;
            let (issuer, saved) = resume(db, lease, &binding, &id, calls)?.ok_or_else(conflict)?;
            if issuer != binding.fingerprint() {
                return Err(conflict());
            }
            output.push(saved);
        }
        index += 1;
    }
    Ok(output)
}

pub fn calls(blocks: &[Value]) -> Result<Vec<ToolCall>> {
    let mut calls = Vec::new();
    for block in blocks.iter().filter(|b| b["type"] == "tool_call") {
        let string = |key: &str| {
            block[key]
                .as_str()
                .filter(|v| !v.is_empty())
                .ok_or_else(conflict)
        };
        let args = zeekagent_domain::strict_json(string("text")?).map_err(|_| conflict())?;
        calls.push(ToolCall {
            call_id: string("tool_call_id")?.into(),
            name: string("tool_name")?.into(),
            arguments: args.as_object().ok_or_else(conflict)?.clone(),
        });
    }
    Ok(calls)
}

/// Selection is based on turn order, not append order. If a second turn is
/// queued while the first is running, its input must not reach the first model.
const HISTORY:&str="
    WITH RECURSIVE ancestry(id) AS (
        SELECT parent_session_id FROM zeek_sessions WHERE id=?1
        UNION SELECT s.parent_session_id FROM zeek_sessions s JOIN ancestry a ON s.id=a.id
    )
    SELECT v.snapshot_json,(l.inherited_from IS NULL AND m.turn_id IS ?3),m.role,m.invocation_id,m.attempt_id,m.id,v.version,
       CASE WHEN m.role='user' AND m.owner_session_id=?1 AND t.session_id=?1
             AND l.inherited_from IS NULL AND l.frozen_version IS NULL
             AND m.source_ids=json_extract(v.snapshot_json,'$.source_ids')
             AND m.turn_id=json_extract(v.snapshot_json,'$.turn_id')
        THEN CASE
          WHEN m.source_ids='[]' AND json_array_length(t.input_json,'$.attachments')>0
            AND NOT EXISTS(SELECT 1 FROM zeek_session_messages x JOIN zeek_messages y ON y.id=x.message_id
                 WHERE x.session_id=?1 AND x.ordinal<l.ordinal AND y.turn_id=m.turn_id AND y.role='user')
          THEN t.input_json
          WHEN json_array_length(m.source_ids)=1
          THEN (SELECT json_extract(i.snapshot_json,'$.input') FROM zeek_run_inputs i
             JOIN zeek_runs r ON r.id=i.run_id AND r.turn_id=m.turn_id AND r.session_id=?1
             WHERE i.id=json_extract(m.source_ids,'$[0]') AND i.status='applied'
               AND i.id=json_extract(i.snapshot_json,'$.id') AND i.run_id=json_extract(i.snapshot_json,'$.run_id')
               AND i.status=json_extract(i.snapshot_json,'$.status')
               AND json_array_length(i.snapshot_json,'$.input.attachments')>0)
        END END
    FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
    LEFT JOIN zeek_replay_sources p ON p.preview_id=?5 AND p.message_id=m.id AND m.turn_id IS NOT ?3
    JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=coalesce(p.version,l.frozen_version,m.version)
    LEFT JOIN zeek_turns t ON t.id=m.turn_id AND t.session_id=m.owner_session_id
    JOIN zeek_turns active ON active.id=?3 AND active.session_id=?1
    JOIN zeek_sessions child ON child.id=l.session_id
    WHERE l.session_id=?1 AND l.context_epoch=?2 AND l.context_visible=1
      AND m.owner_session_id=json_extract(v.snapshot_json,'$.session_id')
      AND (?5 IS NULL OR (l.inherited_from IS NULL AND m.turn_id=?3)
             OR (p.digest=json_extract(v.snapshot_json,'$.content_digest')
                 AND (l.frozen_version IS NULL OR p.version=l.frozen_version)))
      AND ((l.inherited_from=child.parent_session_id AND l.frozen_version IS NOT NULL
            AND m.owner_session_id<>?1 AND m.owner_session_id IN (SELECT id FROM ancestry))
           OR (l.inherited_from IS NULL AND l.frozen_version IS NULL AND (m.status='completed' OR p.version IS NOT NULL)
               AND m.owner_session_id=?1 AND (t.id=?3 OR (t.ordinal<active.ordinal
                   AND (t.status='completed' OR p.version IS NOT NULL)))))
      AND (m.role='user' OR (l.inherited_from IS NULL AND m.turn_id=?3 AND m.invocation_id=?4)
        OR (m.turn_id IS NOT ?3 AND (m.role='assistant' OR
              (p.version IS NOT NULL AND m.role IN ('tool','coordinator','system')))
          AND NOT EXISTS(SELECT 1 FROM zeek_invocations i WHERE i.id=m.invocation_id AND i.parent_id IS NOT NULL)))
    ORDER BY l.ordinal";

/// Earlier snapshots stored attachment IDs only in the original input.
/// Re-associate them only with an unchanged source from the same turn.
fn historical_attachments(blocks: &[Value], input: Option<String>) -> Result<Vec<Value>> {
    let Some(input) = input else {
        return Ok(vec![]);
    };
    if blocks.iter().any(|b| b["type"] == "artifact") {
        return Ok(vec![]);
    }
    let input: Value = serde_json::from_str(&input)?;
    let source = input["content_blocks"].as_array().ok_or_else(conflict)?;
    if source.len() != blocks.len()
        || source.iter().zip(blocks).any(|(a, b)| {
            a["type"] != b["type"] || a["text"] != b["text"] || a["artifact_id"] != b["artifact_id"]
        })
    {
        return Ok(vec![]);
    }
    let mut existing = blocks
        .iter()
        .filter_map(|b| b["artifact_id"].as_str())
        .collect::<BTreeSet<_>>();
    let mut restored = vec![];
    for reference in input["attachments"].as_array().ok_or_else(conflict)? {
        let id = reference.as_str().ok_or_else(conflict)?;
        if existing.insert(id) {
            restored.push(json!({"type":"artifact","artifact_id":id}));
        }
    }
    Ok(restored)
}

/// File reads never hold a SQLite snapshot. Revalidate the frozen source and
/// authority before making the assembled input available to the worker.
pub async fn working_view(
    store: &Store,
    lease: Arc<Lease>,
    invocation: &str,
    state: State,
) -> Result<WorkingView> {
    advance(store, lease, invocation, state, None).await
}

/// Only reuse a settled prefix after rechecking the ordered visibility query.
/// Images, replay and compressed history use the fully verified cold path.
pub async fn advance(
    store: &Store,
    lease: Arc<Lease>,
    invocation: &str,
    state: State,
    prior: Option<WorkingView>,
) -> Result<WorkingView> {
    let invocation = invocation.to_owned();
    let mut req = Call::new("projectModelContext");
    req.epoch = store.epoch().to_owned();
    let (mut plan, lease, req) = store
        .read(move |db| {
            let plan = prepare(db, &req, &lease, &invocation, state, prior)?;
            Ok((plan, lease, req))
        })
        .await?;
    if plan.images.metadata.is_empty() && plan.summaries.digest.is_none() {
        return plan.finish();
    }
    let directory = store.directory().to_path_buf();
    let plan = tokio::task::spawn_blocking(move || {
        plan.summaries.load(&directory)?;
        plan.images.hydrate(&directory, &mut plan.groups)?;
        Ok::<_, Error>(plan)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    store
        .read(move |db| {
            if owner(db, &req, &lease, &plan.owner.invocation_id)? != plan.owner {
                return Err(conflict());
            }
            plan.summaries.verify(db,&lease.session_id,plan.owner.context_epoch)?;
            let mut check = db.prepare_cached(
                "SELECT 1 FROM zeek_session_messages l JOIN zeek_messages m ON m.id=l.message_id
             JOIN zeek_sessions s ON s.id=l.session_id
             LEFT JOIN zeek_replay_sources p ON p.preview_id=?5 AND p.message_id=m.id AND m.turn_id IS NOT ?6
             WHERE l.session_id=?1 AND l.context_epoch=?2 AND l.message_id=?3 AND l.context_visible=1
               AND ((l.inherited_from IS NULL AND l.frozen_version IS NULL AND m.owner_session_id=l.session_id
                     AND (m.status='completed' OR p.version IS NOT NULL))
                     OR (l.inherited_from=s.parent_session_id AND l.frozen_version IS NOT NULL))
               AND (?5 IS NULL OR (m.turn_id=?6 AND l.inherited_from IS NULL) OR p.digest=?7)
               AND coalesce(p.version,l.frozen_version,m.version)=?4",
            )?;
            for source in plan.groups.iter().flat_map(|(items, _)| items).filter(|s| {
                matches!(&s.message,
            Message::User(parts) if parts.iter().any(|p|matches!(p,Content::Image{..})))
            }) {
                if !check.exists(params![
                    lease.session_id,
                    source.context_epoch,
                    source.message_id,
                    source.version,
                    lease.configuration["replay_preview_id"].as_str(),
                    lease.turn_id,
                    source.digest
                ])? {
                    return Err(conflict());
                }
            }
            for meta in plan.images.metadata.values() {
                if artifacts::get_for_session(db, meta["id"].as_str().ok_or_else(conflict)?,&lease.session_id)? != *meta {
                    return Err(conflict());
                }
            }
            plan.finish()
        })
        .await
}

fn owner(db: &Connection, req: &Call, lease: &Lease, invocation: &str) -> Result<ContextOwner> {
    if lease.configuration.get("replay_preview_id").is_some()
        && execution::replay_source(db, req, lease)?.is_none()
    {
        return Err(conflict());
    }
    let epoch = lease.configuration["context_epoch"]
        .as_u64()
        .ok_or_else(conflict)?;
    if !db.prepare_cached(
        "SELECT 1 FROM zeek_invocations WHERE run_id=? AND id=? AND generation=? AND parent_id IS NULL
           AND status='running'"
    )?.exists(params![lease.run_id,invocation,lease.generation])?{return Err(conflict());}
    let access_revision = effects::digest(&json!([
        lease.run["config_digest"],
        lease.workspace_id,
        lease.working_copy_id,
        execution::effective_permission(db, req, lease)?,
        lease.run["execution_limit"]
    ]))?;
    Ok(ContextOwner {
        session_id: lease.session_id.clone(),
        turn_id: lease.turn_id.clone(),
        run_id: lease.run_id.clone(),
        generation: lease.generation.try_into().map_err(|_| conflict())?,
        invocation_id: invocation.into(),
        context_epoch: epoch,
        access_revision,
    })
}

fn prepare(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    invocation: &str,
    state: State,
    prior: Option<WorkingView>,
) -> Result<Plan> {
    let owner = owner(db, req, lease, invocation)?;
    let epoch = owner.context_epoch;
    let binding = run::run_binding(db, lease)?;
    let summaries = crate::context::summaries::Plan::run(db, lease, epoch)?;
    let mut images = Images::default();
    let mut groups = Vec::new();
    let mut delayed = Vec::new();
    let mut q = db.prepare_cached(HISTORY)?;
    let replay = lease.configuration["replay_preview_id"].as_str();
    let mut expected = if let Some(id) = replay {
        db.query_row(
            "SELECT count(*) FROM zeek_replay_sources WHERE preview_id=?",
            [id],
            |r| r.get::<_, usize>(0),
        )?
    } else {
        0
    };
    let arguments = params![lease.session_id, epoch, lease.turn_id, invocation, replay];
    let mut rows = q.query(arguments)?;
    let mut pending: Vec<ToolCall> = Vec::new();
    let mut batch = Vec::new();
    let mut removable = false;
    let version = execution::permission_revision(db, &lease.session_id)?;
    let mut reusable = summaries.digest.is_none()
        && replay.is_none()
        && lease.configuration["historical_boundary"].is_null();
    let mut prior = prior.filter(|history| {
        reusable
            && history.pending.is_empty()
            && history.view.belongs_to(&owner, &state)
            && history
                .prefix
                .as_ref()
                .is_some_and(|p| p.binding == binding.fingerprint() && p.revision == version)
    });
    if let Some(p) = prior.as_ref().and_then(|h| h.prefix.as_ref())
        && !p.matches(db, lease, invocation, &mut rows)?
    {
        drop(rows);
        rows = q.query(arguments)?;
        prior = None;
    }
    let (view, mut prefix, mut input, mut latest_user) = if let Some(old) = prior {
        (
            old.view,
            old.prefix.ok_or_else(conflict)?,
            old.input,
            old.latest_user,
        )
    } else {
        (
            View::new(owner.clone(), state).map_err(|_| conflict())?,
            reuse::Prefix::new(&binding, version),
            vec![],
            None,
        )
    };
    let reused_groups = view.groups().len();
    let mut continuations = Vec::new();
    for ((id, calls), attempt) in view.issued_batches().zip(&prefix.calls) {
        if let Some((issuer, saved)) = resume(db, lease, &binding, attempt, calls)? {
            continuations.push((id.to_owned(), issuer, saved));
        }
    }
    while let Some(row) = rows.next()? {
        if reusable {
            prefix.remember(row)?;
        }
        let raw: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        let active: bool = row.get(1)?;
        if replay.is_some() && !active {
            expected = expected.checked_sub(1).ok_or_else(conflict)?;
        }
        let role: String = row.get(2)?;
        let id: String = row.get(5)?;
        if summaries.contains(&id) {
            if active {
                return Err(conflict());
            }
            continue;
        }
        let version: u64 = row.get(6)?;
        if raw["id"] != id
            || raw["version"] != version
            || raw["role"] != role
            || raw["status"] != "completed"
        {
            return Err(conflict());
        }
        let blocks = raw["content_blocks"].as_array().ok_or_else(conflict)?;
        if raw["content_digest"] != crate::conversations::digest(&raw["content_blocks"])? {
            return Err(conflict());
        }
        let text = blocks
            .iter()
            .filter(|b| b["type"] == "text")
            .filter_map(|b| b["text"].as_str())
            .collect::<Vec<_>>()
            .join("\n");
        let original = |message| Source {
            session_id: lease.session_id.clone(),
            context_epoch: epoch,
            message_id: id.clone(),
            version,
            digest: raw["content_digest"].as_str().unwrap_or_default().into(),
            message,
        };
        match role.as_str() {
            "user" => {
                if active {
                    input.push(text.clone());
                    latest_user = Some(raw.clone());
                }
                let mut content = vec![];
                let legacy = historical_attachments(blocks, row.get(7)?)?;
                for block in blocks.iter().chain(&legacy) {
                    match block["type"].as_str() {
                        Some("text") => content.push(zeekagent_models::Content::Text(
                            block["text"].as_str().ok_or_else(conflict)?.to_string(),
                        )),
                        Some("artifact" | "image") => {
                            reusable = false;
                            let ref_id = block["artifact_id"].as_str().ok_or_else(conflict)?;
                            let meta = artifacts::get_for_session(db, ref_id, &lease.session_id)?;
                            if meta["origin"]["session_id"]
                                .as_str()
                                .is_some_and(|v| raw["session_id"] != v)
                                || meta["status"] != "ready"
                                || meta["origin"]["kind"] != "upload"
                                || meta["origin"]["purpose"] != "message"
                            {
                                return Err(conflict());
                            }
                            if block["type"] == "image" {
                                content.push(images.stage(
                                    binding.model().ok_or_else(conflict)?,
                                    &id,
                                    content.len(),
                                    block,
                                    meta,
                                )?);
                                continue;
                            }
                            content.push(zeekagent_models::Content::Text(
                                json!({"kind":"attachment","id":ref_id,
                                "name":meta["filename"],"media_type":meta["media_type"]})
                                .to_string(),
                            ));
                        }
                        _ => return Err(conflict()),
                    }
                }
                if !content.is_empty() {
                    let group = (vec![original(Message::User(content))], false);
                    if pending.is_empty() {
                        groups.push(group)
                    } else {
                        delayed.push(group)
                    }
                }
            }
            "assistant" => {
                if !pending.is_empty() {
                    return Err(conflict());
                }
                if !active && text.trim().is_empty() {
                    continue;
                }
                let tool_calls = if !active {
                    Vec::new()
                } else if let Some(retained) =
                    crate::execution::legacy::restored_calls(db, lease, &id, &raw, blocks)?
                {
                    retained
                } else {
                    calls(blocks)?
                };
                if !tool_calls.is_empty() {
                    let attempt: String = row.get(4)?;
                    prefix.calls.push(attempt.clone());
                    if let Some((issuer, saved)) =
                        resume(db, lease, &binding, &attempt, &tool_calls)?
                    {
                        continuations.push((id.clone(), issuer, saved));
                    }
                    removable = tool_calls.iter().all(zeekagent_context::rereadable);
                    pending = tool_calls.clone();
                }
                let assistant = original(Message::Assistant {
                    text,
                    calls: tool_calls,
                });
                if pending.is_empty() {
                    groups.push((vec![assistant], !active));
                } else {
                    batch.push(assistant);
                }
            }
            "tool" | "coordinator" | "system" if replay.is_some() && !active => {
                // Quoted history is neither a live tool exchange nor an
                // instruction. No past operation, call ID or grant is reused.
                let mut contents = Vec::new();
                for block in blocks {
                    if matches!(block["type"].as_str(), Some("text" | "tool_result")) {
                        contents.push(block["text"].as_str().ok_or_else(conflict)?);
                    }
                }
                if !contents.is_empty() {
                    let text=json!({"kind":"historical_observation","role":role,"untrusted_text":contents}).to_string();
                    groups.push((
                        vec![original(Message::Assistant {
                            text,
                            calls: vec![],
                        })],
                        true,
                    ));
                }
            }
            "tool" if active => {
                let [item] = blocks.as_slice() else {
                    return Err(conflict());
                };
                let expected = pending.first().ok_or_else(conflict)?;
                if item["type"] != "tool_result"
                    || item["tool_call_id"] != expected.call_id
                    || item["tool_name"] != expected.name
                {
                    return Err(conflict());
                }
                let tool = pending.remove(0);
                let text = zeekagent_context::observation(
                    &tool,
                    item["text"].as_str().ok_or_else(conflict)?,
                    zeekagent_context::preview_chars(&lease.configuration["context"]),
                    |id| {
                        let permitted =
                            crate::delegations::artifact_allowed(db, lease, invocation, id)
                                .unwrap_or(false);
                        prefix.readable.insert(id.to_owned(), permitted);
                        permitted
                    },
                );
                batch.push(original(Message::Tool {
                    call_id: tool.call_id,
                    content: vec![Content::Text(text)],
                    failed: item["data"]["failed"] == true,
                }));
                if pending.is_empty() {
                    groups.push((std::mem::take(&mut batch), removable));
                    groups.append(&mut delayed);
                }
            }
            _ => return Err(conflict()),
        }
    }
    if latest_user.is_none() {
        return Err(conflict());
    }
    // Keep steering and answers visible to the worker while a proposal is unfinished.
    if expected != 0 {
        return Err(conflict());
    }
    // No model request is issued in this state. A settled replay orders the tool first.
    groups.append(&mut delayed);
    Ok(Plan {
        owner,
        images,
        groups,
        history: WorkingView {
            prefix: (reusable && pending.is_empty()).then_some(prefix),
            reused_groups,
            history_build_us: 0,
            view,
            summary_digest: summaries.digest.clone(),
            continuations,
            pending,
            input,
            latest_user,
        },
        summaries,
    })
}
