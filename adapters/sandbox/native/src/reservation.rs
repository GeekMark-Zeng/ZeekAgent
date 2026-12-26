//! An opaque, sibling reservation for a runtime needed by an offline handoff.
//! Neither the file name nor its contents disclose a profile or select a path.
use crate::{Error, Result};
use sha2::{Digest, Sha256};
use std::path::Path;

pub struct RuntimeReservation {
    name: String,
    stamp: Vec<u8>,
}

impl RuntimeReservation {
    pub fn prefix(directory: &Path) -> Result<String> {
        let name = directory
            .file_name()
            .and_then(|value| value.to_str())
            .ok_or(Error::FileConflict)?;
        let slot = hex::encode(Sha256::digest(name.to_lowercase().as_bytes()));
        Ok(format!(".zeekagent-runtime-{slot}-"))
    }

    pub fn new(directory: &Path, binding: &str) -> Result<Self> {
        if binding.len() != 64
            || !binding
                .bytes()
                .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
        {
            return Err(Error::FileConflict);
        }
        let name = format!("{}{binding}.hold", Self::prefix(directory)?);
        let stamp = format!("zeekagent.runtime-reservation.v1\n{name}\n").into_bytes();
        Ok(Self { name, stamp })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    pub fn stamp(&self) -> &[u8] {
        &self.stamp
    }
}
