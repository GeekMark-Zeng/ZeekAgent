//! Offline maintenance. This program never starts a server or a task executor.
#![forbid(unsafe_code)]
use std::{
    fs::File,
    io::{BufReader, Read},
    path::{Path, PathBuf},
    process::ExitCode,
};

use clap::{Parser, Subcommand};
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use thiserror::Error;
use zeekagent_history::{History, Manifest};
use zeekagent_storage::history;
use zeekagent_storage::history::cutover;
mod export;
mod views;

#[derive(clap::Args)]
struct Bound {
    /// The reviewed, independent native profile.
    #[arg(long)]
    target: PathBuf,
    /// Supplied independently from the profile, never inferred.
    #[arg(long)]
    binding_sha256: String,
}

#[derive(clap::Args)]
struct Repair {
    #[command(flatten)]
    binding: Bound,
    #[arg(long)]
    manifest_sha256: String,
    #[arg(long)]
    source_epoch_sha256: String,
    #[arg(long)]
    target_epoch_sha256: String,
    /// Last approved server digest from the retained cutover record.
    #[arg(long)]
    current_server_sha256: String,
    /// Independently verified replacement. This command does not start it.
    #[arg(long)]
    service_program: PathBuf,
    #[arg(long)]
    service_sha256: String,
    #[arg(long)]
    operator: String,
}

#[derive(Parser)]
#[command(version, about = "Verify and migrate a stopped ZeekAgent data copy")]
struct Options {
    #[command(subcommand)]
    action: Command,
}

#[derive(clap::Args)]
struct Protection {
    /// Optional variable name beginning ZEEK_BACKUP_. Defaults to this user's system keyring.
    #[arg(long, value_name = "NAME")]
    key_env: Option<String>,
}

#[derive(clap::Args)]
struct InactiveCopy {
    #[arg(long)]
    backup: PathBuf,
    #[arg(long)]
    target: PathBuf,
    #[arg(long)]
    backup_sha256: String,
    #[command(flatten)]
    protection: Protection,
}

impl Protection {
    fn load(self) -> Result<history::BackupKey, Error> {
        match self.key_env {
            Some(name) => history::BackupKey::environment(&name).map_err(|_| Error::Storage),
            None => Ok(history::BackupKey::System),
        }
    }
}

#[derive(Subcommand)]
enum Command {
    /// Seal a separate stopped database copy and allowlisted assets for offline import.
    Export {
        #[arg(long)]
        stopped_copy: PathBuf,
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        output: PathBuf,
    },
    /// Seal and convert an older stopped copy into a separate candidate for review.
    Upgrade {
        #[arg(long)]
        stopped_copy: PathBuf,
        #[arg(long)]
        assets: PathBuf,
        #[arg(long)]
        package: PathBuf,
        #[arg(long)]
        target: PathBuf,
    },
    /// Extract a pending replacement from a separate cold snapshot. Never modify the recorded directory.
    Recover {
        #[arg(value_enum)]
        action: export::Action,
        #[arg(long)]
        snapshot: PathBuf,
        #[arg(long)]
        recorded_directory: PathBuf,
        #[arg(long)]
        journal_sha256: String,
        #[arg(long)]
        target: PathBuf,
    },
    /// Archive one unreferenced legacy availability probe. Never resolves or retries the request.
    ArchiveProbe {
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        review_sha256: String,
        /// The exact job digest from the read-only candidate status.
        #[arg(long)]
        job_sha256: String,
        #[arg(long)]
        operator: String,
    },
    /// Preflight the full directory affected by a Windows installer or uninstaller.
    CheckStudioInstall {
        #[arg(long)]
        installation: PathBuf,
    },
    /// Check a trusted runtime location against both Studio profiles without resolving credentials.
    CheckRuntimeUpdate {
        #[arg(long)]
        studio_home: PathBuf,
        #[arg(long)]
        runtime: PathBuf,
    },
    /// Fence a stopped, exact legacy source and its independent native candidate.
    CutoverPrepare {
        #[arg(long)]
        source: PathBuf,
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        backup_copy: PathBuf,
        #[arg(long)]
        legacy_program: PathBuf,
        #[arg(long)]
        service_program: PathBuf,
        #[arg(long)]
        review_sha256: String,
        #[arg(long)]
        operator: String,
    },
    /// Inspect version digests, stage and rollback barriers. Never starts either service.
    CutoverStatus {
        #[arg(long)]
        target: PathBuf,
    },
    /// Check both roots, programs, epochs, owners, review and backup while both services remain closed.
    CutoverVerify(Bound),
    /// Admit only the paired native program after a separate review.
    CutoverActivate(Bound),
    /// Retire the candidate and release the old writer only if unchanged.
    CutoverRollback(Bound),
    /// Preserve an already retired Studio candidate before a fresh, separately verified import.
    #[cfg(windows)]
    CutoverArchive {
        #[command(flatten)]
        binding: Bound,
        #[arg(long)]
        backup_copy: PathBuf,
        #[arg(long)]
        package: PathBuf,
        #[arg(long)]
        manifest_sha256: String,
    },
    /// Reopen only the same native recovery path after a blocked rollback.
    CutoverResume(Bound),
    /// Approve a repair build for the same native data after a write. Keep the writer on hold.
    CutoverRebind(Repair),
    /// End observation. The old writer remains fenced and automatic rollback becomes unavailable.
    CutoverComplete(Bound),
    /// Seal a stopped native profile in a separate protected directory.
    Backup {
        #[arg(long)]
        source: PathBuf,
        #[arg(long)]
        target: PathBuf,
        #[command(flatten)]
        protection: Protection,
    },
    /// Open every protected block and check SQLite integrity without publishing a profile.
    Validate {
        #[arg(long)]
        backup: PathBuf,
        #[arg(long)]
        backup_sha256: String,
        #[command(flatten)]
        protection: Protection,
    },
    /// Create a separate inactive candidate. Existing profiles are never replaced.
    Restore(InactiveCopy),
    /// Reclaim unused pages in an inactive copy of a verified native backup.
    Compact(InactiveCopy),
    /// Apply one already admitted answer. No new prompt, model call or external effect is sent.
    ApplyAnswer {
        #[arg(long)]
        package: PathBuf,
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        review_sha256: String,
        #[arg(long)]
        session_id: String,
        #[arg(long)]
        run_id: String,
    },
    /// Verify one suspended owner and prepare a dormant cursor. Never submits a request.
    PrepareResume {
        #[arg(long, required_unless_present = "source", conflicts_with = "source")]
        package: Option<PathBuf>,
        /// Exact, stopped native backup owner. Requires an explicit operator.
        #[arg(long, requires = "operator")]
        source: Option<PathBuf>,
        #[arg(long, requires = "source")]
        operator: Option<String>,
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        review_sha256: String,
        #[arg(long)]
        session_id: String,
        #[arg(long)]
        run_id: String,
    },
    /// Convert a sealed package into a new candidate. Never starts a writer on the original profile.
    Import {
        #[arg(long)]
        package: PathBuf,
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        manifest_sha256: String,
    },
    /// Print the candidate stage, aggregate counts, and blocking review codes only.
    Status {
        #[arg(long)]
        target: PathBuf,
    },
    /// Verify all retained rows and objects against the separately reviewed candidate digest.
    VerifyProfile {
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        review_sha256: String,
        /// Read Studio's visible workspaces, chats, checkpoint pages, evidence and diffs.
        #[arg(long)]
        views: bool,
    },
    /// Activate a reviewed native backup. Legacy imports must use the paired cutover commands.
    Activate {
        /// Complete an individually reviewed native run transfer and fence its old owner.
        #[arg(long)]
        source: Option<PathBuf>,
        #[arg(long)]
        target: PathBuf,
        #[arg(long)]
        review_sha256: String,
    },
    /// Import a sealed checkpoint stream in isolation and verify every link.
    VerifyCheckpoints {
        #[arg(long)]
        archive: PathBuf,
        #[arg(long)]
        manifest: PathBuf,
        /// Digest received separately from the offline exporter.
        #[arg(long)]
        manifest_sha256: String,
    },
}

#[derive(Debug, Error)]
enum Error {
    #[error("The candidate could not be verified or was not approved. Inspect its offline status.")]
    Review,
    #[error("{0}")]
    Stage(Value),
    #[error("The maintenance data is not a local, regular, immutable input.")]
    Source,
    #[error("The supplied manifest does not match the expected data.")]
    Digest,
    #[error("Unable to use protected scratch storage.")]
    Storage,
    #[error("The legacy checkpoint stream failed validation.")]
    Checkpoint,
}

fn local_file(path: &Path) -> Result<File, Error> {
    if !path.is_absolute()
        || path
            .components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err(Error::Source);
    }
    #[cfg(windows)]
    {
        use std::path::{Component, Prefix};
        if !matches!(path.components().next(),Some(Component::Prefix(c)) if matches!(c.kind(),Prefix::Disk(_)))
            || path.components().any(|c| {
                matches!(c,Component::Normal(s) if
                s.to_str().is_none_or(|s|s.contains(':')||s.ends_with(['.',' '])))
            })
        {
            return Err(Error::Source);
        }
    }
    for parent in path.ancestors() {
        let item = parent.symlink_metadata().map_err(|_| Error::Source)?;
        if item.is_symlink() || (parent == path && !item.is_file()) {
            return Err(Error::Source);
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if item.file_attributes() & 0x400 != 0 {
                return Err(Error::Source);
            }
        }
    }
    File::open(path).map_err(|_| Error::Source)
}

fn stage(name: &'static str) -> impl FnOnce(zeekagent_storage::Error) -> Error {
    move |reason| {
        let mut sanitized = history::diagnostic(&reason);
        sanitized["stage"] = json!(name);
        Error::Stage(sanitized)
    }
}

fn execute(command: Command) -> Result<Value, Error> {
    match command {
        Command::Export {
            stopped_copy,
            assets,
            output,
        } => export::publish(&stopped_copy, &assets, &output)
            .map_err(|reason| Error::Stage(json!({"stage":"export","check":reason.code()}))),
        Command::Upgrade {
            stopped_copy,
            assets,
            package,
            target,
        } => {
            let result = export::seal_upgrade(&stopped_copy, &assets, &package, &target)
                .map_err(|reason| Error::Stage(json!({"stage":"upgrade","check":reason.code()})))?;
            let digest = result["manifest_sha256"].as_str().ok_or(Error::Digest)?;
            let mut review = history::import(&package, &target, digest).map_err(stage("import"))?;
            review["manifest_sha256"] = json!(digest);
            Ok(review)
        }
        Command::Recover {
            action,
            snapshot,
            recorded_directory,
            journal_sha256,
            target,
        } => export::recover(
            action,
            &snapshot,
            &recorded_directory,
            &target,
            &journal_sha256,
        )
        .map_err(|reason| Error::Stage(json!({"stage":"recover","check":reason.code()}))),
        Command::ArchiveProbe {
            target,
            review_sha256,
            job_sha256,
            operator,
        } => history::archive_probe(&target, &review_sha256, &job_sha256, &operator)
            .map_err(stage("archive_probe")),
        Command::CheckStudioInstall { installation } => {
            let path = |key| {
                std::env::var_os(key)
                    .filter(|s| !s.is_empty())
                    .map(PathBuf::from)
            };
            let mut homes: Vec<_> = [path("LOCALAPPDATA"), path("APPDATA")]
                .into_iter()
                .flatten()
                .map(|base| base.join("dev.zeekagent.studio"))
                .collect();
            if homes.is_empty() {
                return Err(Error::Source);
            }
            homes.extend(path("STUDIO_PROFILE_DIR"));
            cutover::check_studio_install(&homes, &installation).map_err(stage("runtime_update"))
        }
        Command::CheckRuntimeUpdate {
            studio_home,
            runtime,
        } => cutover::check_runtime_update(&studio_home, &runtime).map_err(stage("runtime_update")),
        Command::CutoverPrepare {
            source,
            target,
            backup_copy,
            legacy_program,
            service_program,
            review_sha256,
            operator,
        } => cutover::prepare(cutover::Request {
            source: &source,
            target: &target,
            backup_copy: &backup_copy,
            legacy_program: &legacy_program,
            service_program: &service_program,
            review_sha256: &review_sha256,
            operator: &operator,
        })
        .map_err(stage("cutover_prepare")),
        Command::CutoverStatus { target } => {
            cutover::status(&target).map_err(stage("cutover_status"))
        }
        Command::CutoverVerify(binding) => {
            cutover::verify(&binding.target, &binding.binding_sha256)
                .map_err(stage("cutover_verify"))
        }
        Command::CutoverActivate(binding) => {
            cutover::activate(&binding.target, &binding.binding_sha256)
                .map_err(stage("cutover_activate"))
        }
        Command::CutoverRollback(binding) => {
            cutover::rollback(&binding.target, &binding.binding_sha256)
                .map_err(stage("cutover_rollback"))
        }
        #[cfg(windows)]
        Command::CutoverArchive {
            binding,
            backup_copy,
            package,
            manifest_sha256,
        } => cutover::archive(cutover::Archive {
            target: &binding.target,
            binding_sha256: &binding.binding_sha256,
            backup_copy: &backup_copy,
            package: &package,
            manifest_sha256: &manifest_sha256,
        })
        .map_err(stage("cutover_archive")),
        Command::CutoverResume(binding) => {
            cutover::resume(&binding.target, &binding.binding_sha256)
                .map_err(stage("cutover_resume"))
        }
        Command::CutoverRebind(input) => cutover::rebind(cutover::Rebind {
            target: &input.binding.target,
            binding_sha256: &input.binding.binding_sha256,
            manifest_sha256: &input.manifest_sha256,
            source_epoch_sha256: &input.source_epoch_sha256,
            target_epoch_sha256: &input.target_epoch_sha256,
            current_server_sha256: &input.current_server_sha256,
            service_program: &input.service_program,
            service_sha256: &input.service_sha256,
            operator: &input.operator,
        })
        .map_err(stage("cutover_rebind")),
        Command::CutoverComplete(binding) => {
            cutover::complete(&binding.target, &binding.binding_sha256)
                .map_err(stage("cutover_complete"))
        }
        Command::Backup {
            source,
            target,
            protection,
        } => history::backup(&source, &target, &protection.load()?).map_err(|_| Error::Review),
        Command::Validate {
            backup,
            backup_sha256,
            protection,
        } => history::validate_backup(&backup, &backup_sha256, &protection.load()?)
            .map_err(|_| Error::Review),
        Command::Restore(InactiveCopy {
            backup,
            target,
            backup_sha256,
            protection,
        }) => history::restore(&backup, &target, &backup_sha256, &protection.load()?)
            .map_err(|_| Error::Review),
        Command::Compact(InactiveCopy {
            backup,
            target,
            backup_sha256,
            protection,
        }) => history::compact(&backup, &target, &backup_sha256, &protection.load()?)
            .map_err(stage("compact")),
        Command::ApplyAnswer {
            package,
            target,
            review_sha256,
            session_id,
            run_id,
        } => history::apply_answer(&package, &target, &review_sha256, &session_id, &run_id)
            .map_err(|_| Error::Review),
        Command::PrepareResume {
            package,
            source,
            operator,
            target,
            review_sha256,
            session_id,
            run_id,
        } => match (package, source, operator) {
            (Some(package), None, None) => {
                history::prepare_resume(&package, &target, &review_sha256, &session_id, &run_id)
            }
            (None, Some(source), Some(operator)) => history::prepare_backup_resume(
                &source,
                &target,
                &review_sha256,
                &session_id,
                &run_id,
                &operator,
            ),
            _ => return Err(Error::Review),
        }
        .map_err(stage("prepare_resume")),
        Command::Import {
            package,
            target,
            manifest_sha256,
        } => history::import(&package, &target, &manifest_sha256).map_err(stage("import")),
        Command::Status { target } => history::status(&target).map_err(|_| Error::Review),
        Command::VerifyProfile {
            target,
            review_sha256,
            views,
        } => {
            let view = history::Inspection::open(&target, &review_sha256)
                .map_err(stage("verify_profile"))?;
            let mut result = json!({"review_sha256":review_sha256,"integrity":"verified"});
            if views {
                result["views"] = views::verify(&view)?;
            }
            Ok(result)
        }
        Command::Activate {
            source,
            target,
            review_sha256,
        } => match source {
            Some(original) => history::activate_backup(&original, &target, &review_sha256),
            None => history::activate(&target, &review_sha256),
        }
        .map_err(stage("activate")),
        Command::VerifyCheckpoints {
            archive,
            manifest,
            manifest_sha256,
        } => {
            let mut bytes = Vec::new();
            local_file(&manifest)?
                .take(65537)
                .read_to_end(&mut bytes)
                .map_err(|_| Error::Source)?;
            if bytes.len() > 65536 || hex::encode(Sha256::digest(&bytes)) != manifest_sha256 {
                return Err(Error::Digest);
            }
            let evidence: Manifest = serde_json::from_slice(&bytes).map_err(|_| Error::Digest)?;
            let temp = tempfile::tempdir().map_err(|_| Error::Storage)?;
            let db =
                Connection::open(temp.path().join("check.sqlite3")).map_err(|_| Error::Storage)?;
            let checked = History::import(db, evidence, BufReader::new(local_file(&archive)?))
                .map_err(|_| Error::Checkpoint)?;
            Ok(
                json!({"verified":checked.manifest().counts,"source_sha256":checked.manifest().source_sha256}),
            )
        }
    }
}

fn main() -> ExitCode {
    match execute(Options::parse().action) {
        Ok(summary) => {
            println!("{summary}");
            ExitCode::SUCCESS
        }
        Err(reason) => {
            eprintln!("{reason}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn review_errors_never_echo_source_details_or_messages() {
        let sample = |check: &str, table: &str| {
            let err = zeekagent_storage::Error::new(409, "source_code", "untrusted record")
                .details(json!({"check":check,"table":table,"value":"untrusted secret"}));
            serde_json::from_str::<Value>(&stage("import")(err).to_string()).unwrap()
        };
        assert_eq!(
            sample("legacy_table", "zeek_messages"),
            json!({
                "check":"legacy_table","table":"zeek_messages","status":409,"stage":"import"
            })
        );
        assert_eq!(
            sample("legacy_table", "untrusted path"),
            json!({
                "check":"legacy_table","status":409,"stage":"import"
            })
        );
        assert_eq!(
            sample("untrusted code", "zeek_messages"),
            json!({
                "check":"validation","status":409,"stage":"import"
            })
        );
    }
}
