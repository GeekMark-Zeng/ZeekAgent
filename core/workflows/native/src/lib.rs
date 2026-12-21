//! Typed workflow documents and journaled transitions.
#![forbid(unsafe_code)]

use serde_json::Value;
use sha2::{Digest, Sha256};
mod bindings;
mod conditions;
mod document;
mod flow;
mod machine;
pub use machine::{Action, Answer, Machine, Step};
mod schemas;
pub use document::compile;
pub use schemas::accepts;

pub fn digest(value: &Value) -> String {
    let mut canonical = value.clone();
    canonical.sort_all_objects();
    let bytes = serde_json::to_vec(&canonical).expect("serializing a JSON value");
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

use serde_json::{Map, json};
use std::collections::{BTreeMap, BTreeSet};

type Object = Map<String, Value>;
pub const COMPILER_VERSION: &str = "zeek.workflow/rust-1";
const MAX_DEPTH: usize = 64;
const MAX_STEPS: usize = 100_000;
const MAX_BYTES: usize = 8 * 1024 * 1024;

#[derive(thiserror::Error, Debug, Clone, Eq, PartialEq)]
pub enum Error {
    #[error("Invalid workflow document.")]
    Document,
    #[error("Code nodes are unavailable in the V1 workflow format.")]
    UnsupportedCode,
    #[error("A workflow exceeded its structural limit.")]
    Limit,
    #[error("Only bounded, local draft 2020-12 schemas are supported.")]
    Schema,
    #[error("A workflow value does not match its schema.")]
    Value,
    #[error("A binding cannot be resolved or does not guarantee the required type.")]
    Binding,
    #[error("Invalid workflow condition.")]
    Condition,
    #[error("A route is missing, unreachable or can leave a join waiting forever.")]
    Route,
    #[error("Unbounded or invalid workflow cycle.")]
    Loop,
    #[error("Workflow state updates conflict.")]
    Conflict,
    #[error("This workflow step is not authorized.")]
    Permission,
    #[error("The workflow checkpoint or step no longer matches its inputs.")]
    Stale,
    #[error("An unresolved action must be reconciled.")]
    Unknown,
}

pub type Result<T> = std::result::Result<T, Error>;

fn text<'a>(value: &'a Value, key: &str) -> Result<&'a str> {
    value[key]
        .as_str()
        .filter(|s| !s.trim().is_empty() && s.len() <= 4096 && !s.contains('\0'))
        .ok_or(Error::Document)
}
fn object(value: &Value) -> Result<&Object> {
    value.as_object().ok_or(Error::Document)
}
fn array(value: &Value) -> Result<&Vec<Value>> {
    value.as_array().ok_or(Error::Document)
}

fn fields(value: &Value, required: &[&str], optional: &[&str]) -> Result<()> {
    let items = object(value)?;
    if required.iter().any(|&name| !items.contains_key(name))
        || items.iter().any(|(name, field)| {
            !required.contains(&name.as_str())
                && (!optional.contains(&name.as_str()) || field.is_null())
        })
    {
        return Err(Error::Document);
    }
    Ok(())
}

fn positive(value: &Value) -> Result<u64> {
    value
        .as_u64()
        .filter(|&v| v > 0 && v <= i64::MAX as u64)
        .ok_or(Error::Document)
}

fn limits(value: &Value, depth: usize, total: &mut usize) -> Result<()> {
    if depth > MAX_DEPTH || *total == 0 {
        return Err(Error::Limit);
    }
    *total -= 1;
    match value {
        Value::Array(items) => {
            for item in items {
                limits(item, depth + 1, total)?
            }
        }
        Value::Object(fields) => {
            for item in fields.values() {
                limits(item, depth + 1, total)?
            }
        }
        _ => {}
    }
    Ok(())
}

fn bounded(value: &Value) -> Result<()> {
    limits(value, 0, &mut { MAX_STEPS })?;
    if serde_json::to_vec(value)
        .map_err(|_| Error::Document)?
        .len()
        > MAX_BYTES
    {
        return Err(Error::Limit);
    }
    Ok(())
}

#[derive(Clone)]
pub struct Graph {
    document: Value,
    input: Value,
    state: Value,
    output: Value,
    inputs: BTreeMap<String, Value>,
    outputs: BTreeMap<String, Value>,
    edges: BTreeSet<(String, String)>,
    parents: BTreeMap<String, BTreeSet<String>>,
    loops: BTreeMap<(String, String), String>,
    bodies: BTreeMap<String, BTreeSet<String>>,
}

impl Graph {
    pub fn document(&self) -> &Value {
        &self.document
    }
    pub fn input_schema(&self) -> &Value {
        &self.input
    }
    pub fn output_schema(&self) -> &Value {
        &self.output
    }
    pub fn node_input(&self, name: &str) -> Option<&Value> {
        self.inputs.get(name)
    }
    pub fn node_output(&self, name: &str) -> Option<&Value> {
        self.outputs.get(name)
    }
    pub fn document_digest(&self) -> String {
        digest(&self.document)
    }
    pub fn fingerprint(&self, resources: &Value) -> String {
        digest(
            &json!({"document_digest":self.document_digest(),"resource_digests":resources,
            "compiler_version":COMPILER_VERSION,"edges":self.edges}),
        )
    }
    pub fn scopes(&self) -> impl Iterator<Item = (&str, &Value)> {
        self.document["nodes"]
            .as_object()
            .unwrap()
            .iter()
            .map(|(k, v)| (k.as_str(), v))
    }
}
