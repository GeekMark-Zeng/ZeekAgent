//! Forward-only offline repair of an observed writer. The immutable old
//! marker binds the original transfer. A separate digest for each change
//! prevents stale maintenance commands from reopening a different build.
use super::*;
use std::collections::BTreeSet;

pub(super) const REBIND: &str = "native_program_rebound";
const FORMAT: &str = "zeekagent.cutover.forward-repair.v1";

pub struct Rebind<'a> {
    pub target: &'a Path,
    pub binding_sha256: &'a str,
    pub manifest_sha256: &'a str,
    pub source_epoch_sha256: &'a str,
    pub target_epoch_sha256: &'a str,
    pub current_server_sha256: &'a str,
    pub service_program: &'a Path,
    pub service_sha256: &'a str,
    pub operator: &'a str,
}

#[derive(Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Replacement {
    previous: String,
    replacement: Resource,
    operator_sha256: String,
    write_sha256: String,
    effect_sha256: Option<String>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Archive {
    format: String,
    // Keep the original bytes, including field order. They must still hash
    // to the independent marker installed in the legacy directory.
    original: String,
    replacements: Vec<Replacement>,
}

pub(super) struct Programs {
    archive: Archive,
    digests: Vec<String>,
    initial: Resource,
}

fn sha(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit())
}

impl Programs {
    pub(super) fn approved(&self) -> impl Iterator<Item = &Resource> {
        std::iter::once(&self.initial).chain(
            self.archive
                .replacements
                .iter()
                .map(|revision| &revision.replacement),
        )
    }

    pub(super) fn protects(&self, runtime: &Path) -> bool {
        self.approved()
            .any(|program| program.path.starts_with(runtime))
    }

    pub(super) fn owner(&self) -> &str {
        &self.digests[0]
    }

    pub(super) fn repaired(&self) -> bool {
        !self.archive.replacements.is_empty()
    }

    pub(super) fn digest(&self, index: usize) -> Result<&str> {
        self.digests
            .get(index)
            .map(String::as_str)
            .ok_or_else(changed)
    }

    pub(super) fn check_barriers(&self, index: usize, state: &State) -> Result<()> {
        let item = self.archive.replacements.get(index).ok_or_else(changed)?;
        if state.write.as_ref().map(hash).as_ref() != Some(&item.write_sha256)
            || item.effect_sha256.is_some() && item.effect_sha256 != state.effect.as_ref().map(hash)
        {
            return Err(changed());
        }
        Ok(())
    }

    pub(super) fn describe(&self, report: &mut Value) {
        if self.repaired() {
            report["owner_binding_sha256"] = json!(self.owner());
            report["repairs"] = json!(self.archive.replacements.iter().zip(&self.digests[1..])
                .map(|(item, digest)| json!({
                    "binding_sha256":digest, "previous_server_sha256":item.previous,
                    "server_sha256":item.replacement.sha256, "operator_sha256":item.operator_sha256
                })).collect::<Vec<_>>());
        }
    }

    pub(super) fn decode(raw: String, expected: &str) -> Result<(Pair, Self)> {
        if hash(&raw) != expected {
            return Err(changed());
        }
        let parsed = super::super::parse(&raw)?;
        let (mut pair, mut archive): (Pair, Archive) = if parsed["format"] == FORMAT {
            let archive: Archive = serde_json::from_value(parsed)?;
            if archive.replacements.is_empty() {
                return Err(changed());
            }
            (
                serde_json::from_value(super::super::parse(&archive.original)?)?,
                archive,
            )
        } else {
            (
                serde_json::from_value(parsed)?,
                Archive {
                    format: FORMAT.into(),
                    original: raw,
                    replacements: vec![],
                },
            )
        };
        let initial = pair.service.clone();
        let mut digests = vec![hash(&archive.original)];
        let mut seen = BTreeSet::from([
            pair.original.sha256.clone(),
            pair.previous.sha256.clone(),
            pair.service.sha256.clone(),
        ]);
        for change in std::mem::take(&mut archive.replacements) {
            let new = &change.replacement;
            package::local_name(&new.path)?;
            if change.previous != pair.service.sha256
                || pair.service.bundle.is_some() && new.bundle.is_none()
                || !sha(&change.operator_sha256)
                || !sha(&new.sha256)
                || !seen.insert(new.sha256.clone())
                || new.bytes == 0
                || new.path.starts_with(&pair.legacy.path)
                || new.path.starts_with(&pair.native.path)
                || new.path == pair.previous.path
                || new.path == pair.backup.path
            {
                return Err(changed());
            }
            pair.service = new.clone();
            archive.replacements.push(change);
            digests.push(hash(serde_json::to_string(&archive)?));
        }
        if digests.last().map(String::as_str) != Some(expected) {
            return Err(changed());
        }
        Ok((
            pair,
            Self {
                archive,
                digests,
                initial,
            },
        ))
    }
}

/// The live native projection legitimately differs from its initial review.
/// Validate its origin and authorization without editing the run ledger or
/// treating an unconfirmed result as a reason to release the old writer.
pub(super) fn verify_source(db: &Connection, pair: &Pair) -> Result<()> {
    review::check_marker(db, Some(&pair.review_sha256))?;
    let (saved, digest) = manifest(db, &pair.review_sha256)?;
    if digest != pair.manifest_sha256
        || saved.source_revision != pair.source_revision
        || saved.source_sha256 != pair.original.sha256
        || metadata(db)?.0 != pair.source_epoch
        || epoch(db)? != pair.target_epoch
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_history_transfer WHERE id=1 AND stage='activated'
             AND activated_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM zeek_backup_review)",
            )?
            .exists([])?
    {
        return Err(changed());
    }
    studio::check_layout(&pair.legacy.path, &pair.native.path)?;
    studio::stable_program(&pair.service.path)?;
    studio::stable_program(&pair.previous.path)?;
    files::assets(&pair.legacy.path, &saved)?;
    workspaces::PrivatePaths::require_program(db, &pair.service.path, None, &[])?;
    projection::require_disjoint_roots(
        db,
        &[
            &pair.native.path,
            &pair.legacy.path,
            &pair.backup.path,
            &pair.service.path,
        ],
    )
}

/// Persist the entire approval and its audit transition in the same exclusive
/// transaction. A lost reply permits only the identical retry while held.
pub fn rebind(request: Rebind<'_>) -> Result<Value> {
    #[cfg(windows)]
    let _register = zeekagent_sandbox::register_runtime().map_err(|_| busy())?;
    let actor = request.operator.trim();
    if actor.is_empty() || actor.len() > 128 || actor.chars().any(char::is_control) {
        return Err(invalid());
    }
    let profile = profile(request.target)?;
    let mut db = transfer::open(&profile)?;
    let mut state = registered(&db)?.ok_or_else(changed)?;
    let pair = &mut state.pair;
    if state.closed
        || state.transfer_stage != "activated"
        || !matches!(state.phase.as_str(), "active" | "held")
        || state.write.is_none()
        || pair.native.path != profile.root
        || pair.manifest_sha256 != request.manifest_sha256
        || hash(&pair.source_epoch) != request.source_epoch_sha256
        || hash(&pair.target_epoch) != request.target_epoch_sha256
    {
        return Err(changed());
    }
    let fresh = request.binding_sha256 == state.digest;
    let previous = &state.programs.digests;
    if fresh && request.current_server_sha256 != pair.service.sha256
        || !fresh
            && (state.phase != "held"
                || previous
                    .iter()
                    .rev()
                    .nth(1)
                    .is_none_or(|d| d != request.binding_sha256))
    {
        return Err(changed());
    }
    let (mut replacement, _pin) = Resource::inspect(request.service_program)?;
    studio::stable_program(&replacement.path)?;
    if replacement.sha256 != request.service_sha256 {
        return Err(changed());
    }
    let mut runtime_files = vec![];
    runtime::bind(
        &db,
        &mut replacement,
        runtime::Role::Native,
        &[],
        &mut runtime_files,
    )?;
    if pair.service.bundle.is_some() && replacement.bundle.is_none() {
        return Err(changed());
    }
    let revision = Replacement {
        previous: request.current_server_sha256.to_owned(),
        replacement,
        operator_sha256: hash(actor),
        write_sha256: hash(state.write.as_ref().ok_or_else(changed)?),
        effect_sha256: state.effect.as_ref().map(hash),
    };
    if fresh {
        pair.service = revision.replacement.clone();
    } else if state.programs.archive.replacements.last() != Some(&revision) {
        return Err(changed());
    }
    // The replaced native program may have been lost. The legacy program,
    // rejected writer, independent backup, and new build must all still pin.
    let _guards = files::check(pair, state.programs.owner(), true)?;
    crate::providers::verify_history_credentials(&db)
        .map_err(super::super::stage("credentials"))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let locked = current(&tx, &profile.root, &state.digest)?;
    if locked.phase != state.phase
        || locked.closed
        || locked.write != state.write
        || locked.effect != state.effect
    {
        return Err(changed());
    }
    verify_source(&tx, pair)?;
    review::integrity(&tx)?;
    if fresh {
        state.programs.archive.replacements.push(revision);
        let encoded = serde_json::to_string(&state.programs.archive)?;
        let digest = hash(&encoded);
        if tx.execute(
            "UPDATE zeek_cutover SET phase='held',binding=?,digest=?
             WHERE id=1 AND phase=? AND digest=? AND first_write IS NOT NULL AND closed_at IS NULL",
            params![encoded, digest, state.phase, state.digest],
        )? != 1
        {
            return Err(changed());
        }
        record(&tx, &digest, "held", REBIND)?;
    }
    // Read back and validate the full chain before making it durable.
    let status = summary(&tx)?;
    let service_hold = reservations::stage(&pair.service, state.programs.owner())?;
    tx.commit()?;
    reservations::publish(service_hold)?;
    Ok(status)
}
