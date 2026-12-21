//! Deterministic memory policies. The service resolves active identities and
//! supplied evidence; this crate never opens a database, model or workspace.
#![forbid(unsafe_code)]
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use unicode_casefold::UnicodeCaseFold;
use unicode_normalization::UnicodeNormalization;
mod coordination;
pub use coordination::{Preference, explicit_preference, retrieval_expression};

#[derive(Debug, PartialEq, Eq, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Scope {
    User,
    Workspace,
}

#[derive(Debug, PartialEq, Eq, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Category {
    Preference,
    Structure,
    Decision,
    Constraint,
}

#[derive(Debug, PartialEq, Eq, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Active,
    Superseded,
    Expired,
}

#[derive(Debug, PartialEq, Eq, thiserror::Error)]
pub enum Error {
    #[error("The memory value is invalid.")]
    Invalid,
    #[error("The source does not identify a current user instruction.")]
    Evidence,
    #[error("The memory candidate changed or was suppressed.")]
    Changed,
    #[error("The semantic vectors do not describe the same embedding space.")]
    Incompatible,
}

/// Match the historical journal's JSON-string hash after NFKC case folding.
pub fn fingerprint(content: &str) -> String {
    let text = content.nfkc().case_fold().collect::<String>();
    let normalized = text.split_whitespace().collect::<Vec<_>>().join(" ");
    let bytes = serde_json::to_vec(&normalized).expect("string serialization");
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

pub fn cosine(a: &[f64], b: &[f64]) -> Result<f64, Error> {
    if a.is_empty() || a.len() != b.len() || a.iter().chain(b).any(|v| !v.is_finite()) {
        return Err(Error::Incompatible);
    }
    let scale = |v: &[f64]| v.iter().fold(0.0f64, |acc, item| acc.max(item.abs()));
    let (left, right) = (scale(a), scale(b));
    if left == 0.0 || right == 0.0 {
        return Err(Error::Incompatible);
    }
    let (mut ab, mut aa, mut bb) = (0.0, 0.0, 0.0);
    for (a, b) in a.iter().zip(b) {
        let (a, b) = (*a / left, *b / right);
        ab += a * b;
        aa += a * a;
        bb += b * b;
    }
    Ok((ab / (aa * bb).sqrt()).clamp(-1.0, 1.0))
}
