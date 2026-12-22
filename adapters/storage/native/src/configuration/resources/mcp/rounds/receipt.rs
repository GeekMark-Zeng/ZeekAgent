//! Protocol receipts are immutable and scoped to a single operation. The
//! peer's private continuation is stored sealed; no replayable server state
//! appears in the question, model transcript or operation snapshot.
use super::*;
use crate::{
    artifacts::{self, PreparedOutput},
    configuration::journal,
};
use base64::{Engine, engine::general_purpose::STANDARD};
use zeroize::Zeroizing;

const DOMAIN: &[u8] = b"ZeekAgent MCP interactive receipt v1";
const MAX_STORED: u64 = (zeekagent_mcp::LIMIT as u64) * 2;

fn master(db: &Connection) -> Result<Zeroizing<[u8; 32]>> {
    Ok(Zeroizing::new(db.query_row(
        "SELECT signing_key FROM native_profile WHERE id=1",
        [],
        |r| r.get(0),
    )?))
}

fn envelope(op: &Value) -> Result<Vec<u8>> {
    Ok(serde_json::to_vec(&json!([
        op["id"],
        op["run_id"],
        op["generation"],
        op["invocation_id"],
        op["action_digest"]
    ]))?)
}

pub(super) struct Evidence {
    child: Option<PreparedOutput>,
    parent: Option<PreparedOutput>,
}

impl Evidence {
    pub async fn stage(
        store: &Arc<Store>,
        task: &Task,
        op: &Value,
        payload: &Value,
        interactive: bool,
        replay: bool,
    ) -> Result<Self> {
        let key = if interactive && !replay {
            Some(store.read(master).await?)
        } else {
            None
        };
        let store = store.clone();
        let lease = task.lease.clone();
        let call_id = task.call_id.clone();
        let payload = payload.clone();
        let parent = field(&op["normalized_action"], "parent_operation_id")?.to_owned();
        let name = field(&op["normalized_action"], "adapter")?.to_owned();
        let child = field(op, "id")?.to_owned();
        let identity = envelope(op)?;
        tokio::task::spawn_blocking(move || {
            let owner = Owner::Run(&lease);
            let child = if replay {
                None
            } else {
                let bytes = if let Some(secret) = key {
                    let sealed = journal::seal_record(&secret, DOMAIN, &identity, &payload)?;
                    serde_json::to_vec(
                        &json!({"format":"mcp-round.v1","sealed":STANDARD.encode(sealed)}),
                    )?
                } else {
                    serde_json::to_vec(&payload)?
                };
                Some(artifacts::prepare_output(
                    &store,
                    owner,
                    &child,
                    "mcp-round.json",
                    "application/json",
                    &bytes,
                    MAX_STORED,
                )?)
            };
            let parent = if interactive {
                None
            } else {
                let bytes =
                    serde_json::to_vec(&json!({"type":"tool","name":name,"tool_call_id":call_id,
                "content":payload["content"],"artifact":payload["structuredContent"]}))?;
                Some(artifacts::prepare_output(
                    &store,
                    owner,
                    &parent,
                    "mcp-result.json",
                    "application/json",
                    &bytes,
                    MAX_STORED,
                )?)
            };
            Ok(Self { child, parent })
        })
        .await
        .map_err(|_| Error::unavailable())?
    }

    fn publish(
        db: &Connection,
        req: &Call,
        owner: Owner<'_>,
        data: &PreparedOutput,
        tool: &str,
    ) -> Result<Value> {
        let meta = artifacts::attach(
            db,
            req,
            owner,
            data,
            json!({"kind":"tool","purpose":"evidence","tool_name":tool}),
        )?;
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('artifact',?,'operation',?,'Approved MCP receipt')",
            params![meta["id"].as_str(), meta["origin"]["operation_id"].as_str()],
        )?;
        Ok(json!({"artifact_id":meta["id"],"digest":meta["digest"]}))
    }

    pub fn child(
        &self,
        db: &Connection,
        req: &Call,
        owner: Owner<'_>,
        tool: &str,
        interactive: bool,
    ) -> Result<Value> {
        let mut value = Self::publish(
            db,
            req,
            owner,
            self.child.as_ref().ok_or_else(conflict)?,
            tool,
        )?;
        value["input_required"] = json!(interactive);
        Ok(value)
    }

    pub fn parent(
        &self,
        db: &Connection,
        req: &Call,
        owner: Owner<'_>,
        tool: &str,
    ) -> Result<Value> {
        Self::publish(
            db,
            req,
            owner,
            self.parent.as_ref().ok_or_else(conflict)?,
            tool,
        )
    }
}

pub(super) async fn load(store: &Store, op: &Value) -> Result<Value> {
    let receipt = &op["result"];
    let (meta, bytes) =
        artifacts::download(store, field(receipt, "artifact_id")?.to_owned()).await?;
    if bytes.len() as u64 > MAX_STORED
        || meta["digest"] != receipt["digest"]
        || meta["status"] != "ready"
        || meta["media_type"] != "application/json"
    {
        return Err(conflict());
    }
    let raw = zeekagent_domain::strict_json(std::str::from_utf8(&bytes).map_err(|_| conflict())?)
        .map_err(|_| conflict())?;
    if receipt["reconciled"] == true {
        if meta["origin"]["kind"] != "upload" || meta["origin"]["purpose"] != "evidence" {
            return Err(conflict());
        }
        let op = op.clone();
        return store
            .read(move |db| effects::mcp::reconciliation::validated(db, &op, &raw))
            .await;
    }
    if meta["origin"]["operation_id"] != op["id"]
        || meta["origin"]["run_id"] != op["run_id"]
        || meta["origin"]["generation"] != op["generation"]
    {
        return Err(conflict());
    }
    if receipt["input_required"] == true {
        if raw["format"] != "mcp-round.v1" {
            return Err(conflict());
        }
        let secret = store.read(master).await?;
        return journal::open_record(
            &secret,
            DOMAIN,
            &envelope(op)?,
            STANDARD
                .decode(field(&raw, "sealed")?)
                .map_err(|_| conflict())?,
        );
    }
    Ok(raw)
}
