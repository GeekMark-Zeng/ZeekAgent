//! Project a byte-authenticated transcript into an explicit native graph.
//! An index row can only be constructed from a validated record. A pruned
//! predecessor is neither a graph edge nor authority to execute a task.
use super::{
    Audit, Error, MAX_ROW, Manifest, Result,
    record::{Record, valid_id},
};
use serde_json::Value;

pub struct Row {
    pub kind: String,
    pub owner: String,
    pub namespace: String,
    pub id: String,
    pub parent: Option<String>,
    pub task: String,
    pub slot: i64,
    pub dependencies: Vec<(String, String)>,
    pub full_state: bool,
}

pub struct Validator {
    manifest: Manifest,
    audit: Audit,
}

impl Validator {
    pub fn new(manifest: Manifest) -> Result<Self> {
        manifest.validate()?;
        Ok(Self {
            manifest,
            audit: Audit::default(),
        })
    }
    pub fn append(&mut self, line: &[u8], value: Value) -> Result<Row> {
        if line.len() as u64 > MAX_ROW || !line.ends_with(b"\n") {
            return Err(Error::Format);
        }
        let record: Record = serde_json::from_value(value).map_err(|_| Error::Format)?;
        let i = record.identity()?;
        let mut dependencies = vec![];
        let mut full_state = true;
        if let Record::Checkpoint { metadata, .. } = &record {
            if let Some(parents) = metadata.get("parents") {
                let parents = parents.as_object().ok_or(Error::Identity)?;
                for (namespace, parent) in parents {
                    let parent = parent
                        .as_str()
                        .filter(|id| valid_id(id))
                        .ok_or(Error::Identity)?;
                    if namespace.contains('\0') {
                        return Err(Error::Identity);
                    }
                    dependencies.push((namespace.clone(), parent.into()));
                }
            }
            full_state = metadata
                .get("counters_since_delta_snapshot")
                .is_none_or(|v| v.is_null() || v.as_object().is_some_and(|obj| obj.is_empty()));
        }
        self.audit.observe(i.kind, line);
        Ok(Row {
            kind: i.kind.to_owned(),
            owner: i.owner.to_owned(),
            namespace: i.namespace.to_owned(),
            id: i.id.to_owned(),
            parent: i.parent.map(str::to_owned),
            task: i.task.to_owned(),
            slot: i.idx,
            dependencies,
            full_state,
        })
    }
    pub fn finish(self) -> Result<()> {
        self.audit.verify_stream(&self.manifest)
    }
}
