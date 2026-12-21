//! The opaque provider continuation is bound to one issued batch. Neither messages,
//! logs nor public snapshots need a serialization of the raw state.
use std::collections::BTreeMap;

use ring::{
    aead, hkdf,
    rand::{SecureRandom, SystemRandom},
};
use sha2::{Digest, Sha256};
use zeroize::{Zeroize, Zeroizing};

use super::{Binding, ConfigError, Continuation, Invocation, ToolCall, call_digest, scope};

const VERSION: &[u8] = b"ZC\x01";
const LABEL: &[u8] = b"ZeekAgent provider continuation v1";
const SALT_SIZE: usize = 32;
type Result<T> = std::result::Result<T, ConfigError>;

pub(super) fn issuance(
    binding: &Binding,
    issued: &Invocation,
    calls: &[ToolCall],
) -> Result<[u8; 32]> {
    issued
        .validate(binding)
        .map_err(|_| ConfigError::Identity)?;
    if calls.is_empty() || binding.model().is_none() {
        return Err(ConfigError::Identity);
    }
    let owner = scope(binding, issued).map_err(|_| ConfigError::Identity)?;
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &(owner, &issued.operation_id, issued.generation))
        .map_err(|_| ConfigError::Identity)?;
    for call in calls {
        hash.update(call_digest(call).map_err(|_| ConfigError::Identity)?);
    }
    Ok(hash.finalize().into())
}

fn key(profile: &[u8; 32], salt: &[u8]) -> Result<aead::LessSafeKey> {
    let secret = hkdf::Salt::new(hkdf::HKDF_SHA256, salt).extract(profile);
    let info = [LABEL];
    let material = secret
        .expand(&info, &aead::AES_256_GCM)
        .map_err(|_| ConfigError::Identity)?;
    Ok(aead::LessSafeKey::new(material.into()))
}

impl Drop for Continuation {
    fn drop(&mut self) {
        for (_, signature) in self.signatures.values_mut() {
            signature.zeroize();
        }
    }
}

impl Continuation {
    /// Accept only the original issuing operation and the entire ordered call batch.
    /// The profile key remains owned by the trusted checkpoint store.
    pub fn seal_for_checkpoint(
        &self,
        binding: &Binding,
        issued: &Invocation,
        calls: &[ToolCall],
        profile_key: &[u8; 32],
    ) -> Result<Vec<u8>> {
        let origin = issuance(binding, issued, calls)?;
        if self.origin != origin || self.signatures.is_empty() {
            return Err(ConfigError::Identity);
        }
        let mut random = [0u8; SALT_SIZE + aead::NONCE_LEN];
        SystemRandom::new()
            .fill(&mut random)
            .map_err(|_| ConfigError::Identity)?;
        let (salt, nonce) = random.split_at(SALT_SIZE);
        let nonce =
            aead::Nonce::try_assume_unique_for_key(nonce).map_err(|_| ConfigError::Identity)?;
        let sealed = key(profile_key, salt)?;
        let state = self
            .signatures
            .iter()
            .map(|(id, (_, token))| (id, token))
            .collect::<BTreeMap<_, _>>();
        let mut data = Zeroizing::new(
            serde_json::to_vec(&(self.delegate, state)).map_err(|_| ConfigError::Identity)?,
        );
        sealed
            .seal_in_place_append_tag(nonce, aead::Aad::from(origin), &mut *data)
            .map_err(|_| ConfigError::Identity)?;
        if data.len() > crate::StreamLimits::default().max_bytes {
            return Err(ConfigError::Identity);
        }
        let mut out = Vec::with_capacity(VERSION.len() + random.len() + data.len());
        out.extend_from_slice(VERSION);
        out.extend_from_slice(&random);
        out.extend_from_slice(&data);
        Ok(out)
    }

    pub fn unseal_from_checkpoint(
        binding: &Binding,
        issued: &Invocation,
        calls: &[ToolCall],
        profile_key: &[u8; 32],
        sealed: &[u8],
    ) -> Result<Self> {
        let origin = issuance(binding, issued, calls)?;
        let bytes = sealed.strip_prefix(VERSION).ok_or(ConfigError::Identity)?;
        let (salt, bytes) = bytes
            .split_at_checked(SALT_SIZE)
            .ok_or(ConfigError::Identity)?;
        let (nonce, ciphertext) = bytes
            .split_at_checked(aead::NONCE_LEN)
            .ok_or(ConfigError::Identity)?;
        if ciphertext.len() > crate::StreamLimits::default().max_bytes {
            return Err(ConfigError::Identity);
        }
        let mut data = Zeroizing::new(ciphertext.to_vec());
        let nonce =
            aead::Nonce::try_assume_unique_for_key(nonce).map_err(|_| ConfigError::Identity)?;
        let plain = key(profile_key, salt)?
            .open_in_place(nonce, aead::Aad::from(origin), &mut data)
            .map_err(|_| ConfigError::Identity)?;
        let (delegate, mut state): (Option<[u8; 32]>, BTreeMap<String, String>) =
            serde_json::from_slice(plain).map_err(|_| ConfigError::Identity)?;
        if delegate.is_none() != binding.dependencies().is_empty()
            || delegate.is_some_and(|fingerprint| {
                !binding
                    .dependencies()
                    .values()
                    .any(|child| child.fingerprint() == fingerprint)
            })
        {
            return Err(ConfigError::Identity);
        }
        let mut signatures = BTreeMap::new();
        for call in calls {
            if let Some(signature) = state.remove(&call.call_id) {
                let digest = call_digest(call).map_err(|_| ConfigError::Identity)?;
                signatures.insert(call.call_id.clone(), (digest, signature));
            }
        }
        if !state.is_empty() || signatures.is_empty() {
            return Err(ConfigError::Identity);
        }
        Ok(Self {
            origin,
            delegate,
            scope: scope(binding, issued).map_err(|_| ConfigError::Identity)?,
            signatures,
        })
    }
}
