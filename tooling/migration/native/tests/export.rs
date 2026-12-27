//! Exercise the public maintenance command on private, closed snapshots.
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Output},
};
use zeekagent_storage::history;

struct Copy {
    _folder: tempfile::TempDir,
    path: PathBuf,
    assets: PathBuf,
    output: PathBuf,
}
fn digest(path: &Path) -> String {
    hex::encode(Sha256::digest(fs::read(path).unwrap()))
}

impl Copy {
    fn new() -> Self {
        Self::revision(26)
    }
    fn revision(revision: u64) -> Self {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("stopped.db");
        let assets = folder.path().join("assets");
        let output = folder.path().join("package");
        fs::create_dir(&assets).unwrap();
        let db = Connection::open(&path).unwrap();
        let layout: Value =
            serde_json::from_str(include_str!("../src/export/layouts.json")).unwrap();
        for (name, table) in layout.as_object().unwrap() {
            if table["since"].as_u64().unwrap() > revision {
                continue;
            }
            let columns = table["columns"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|v| revision >= 20 || name != "zeek_workspaces" || *v != "purpose_revision")
                .map(|s| s.to_string())
                .collect::<Vec<_>>();
            db.execute(&format!("CREATE TABLE {name} ({})", columns.join(",")), [])
                .unwrap();
        }
        db.execute(
            "INSERT INTO zeek_schema_version VALUES(?)",
            [format!("current-{revision}")],
        )
        .unwrap();
        let versions = json!({"langgraph":"1.3.3","langgraph-checkpoint":"4.3.2","langgraph-checkpoint-sqlite":"3.2.0"});
        db.execute(
            "INSERT INTO zeek_service_meta VALUES('framework_versions',?,1)",
            [versions.to_string()],
        )
        .unwrap();
        db.execute(
            "INSERT INTO zeek_service_meta VALUES('event_signing_key','retire-this',1)",
            [],
        )
        .unwrap();
        Self {
            _folder: folder,
            path,
            assets,
            output,
        }
    }
    fn run(&self) -> Output {
        Command::new(env!("CARGO_BIN_EXE_zeekagent-migrate"))
            .arg("export")
            .arg("--stopped-copy")
            .arg(&self.path)
            .arg("--assets")
            .arg(&self.assets)
            .arg("--output")
            .arg(&self.output)
            .output()
            .unwrap()
    }
    fn reject(&self) {
        let result = self.run();
        assert_eq!(result.status.code(), Some(1), "{:?}", result);
        assert!(!self.output.exists());
    }
    fn publish(&self) -> String {
        let before = digest(&self.path);
        let result = self.run();
        assert!(result.status.success(), "{:?}", result);
        let sum = serde_json::from_slice::<Value>(&result.stdout).unwrap()["manifest_sha256"]
            .as_str()
            .unwrap()
            .to_owned();
        assert_eq!(sum, digest(&self.output.join("manifest.json")));
        assert_eq!(before, digest(&self.path));
        sum
    }
}

#[test]
fn exports_a_stopped_copy_without_carrying_the_private_signing_key() {
    let sample = Copy::new();
    let hash = sample.publish();
    let lines = fs::read_to_string(sample.output.join("entities.ndjson")).unwrap();
    assert!(!lines.contains("retire-this"));
    let manifest: Value =
        serde_json::from_slice(&fs::read(sample.output.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(manifest["entities"]["retired_event_keys"], 1);
    let target = sample._folder.path().join("candidate");
    let report = history::import(&sample.output, &target, &hash).unwrap();
    assert_eq!(report["stage"], "review");
}

#[test]
fn the_transfer_preserves_profile_and_common_instructions_as_distinct_sources() {
    let sample = Copy::new();
    let target = sample._folder.path().join("candidate");
    fs::create_dir_all(sample.assets.join("home/.agents")).unwrap();
    fs::write(sample.assets.join("home/.agents/AGENTS.md"), "Common rule").unwrap();
    fs::write(sample.assets.join("AGENTS.md"), "Profile rule").unwrap();
    let hash = sample.publish();
    let report = history::import(&sample.output, &target, &hash).unwrap();
    assert_eq!(report["stage"], "review");
    assert_eq!(
        fs::read_to_string(target.join("AGENTS.md")).unwrap(),
        "Profile rule"
    );
    assert_eq!(
        fs::read_to_string(target.join("home/.agents/AGENTS.md")).unwrap(),
        "Common rule"
    );
}

#[test]
fn refuses_a_service_path_even_when_it_has_closed() {
    let mut sample = Copy::new();
    let direct = sample.path.with_file_name("zeek.db");
    fs::rename(&sample.path, &direct).unwrap();
    sample.path = direct;
    sample.reject();
}

#[test]
fn a_journal_stops_export_before_any_publication() {
    let sample = Copy::new();
    fs::write(sample.path.with_file_name("stopped.db-wal"), []).unwrap();
    sample.reject();
}

#[test]
fn a_restore_flag_without_a_bound_review_does_not_clear_the_hold() {
    let sample = Copy::new();
    Connection::open(&sample.path).unwrap().execute(
        "INSERT INTO zeek_service_meta VALUES('database_restore','{\"state\":\"activated\"}',1)",[]
    ).unwrap();
    sample.reject();
}

#[test]
fn rejects_inline_credentials_without_echoing_the_value() {
    let sample = Copy::new();
    fs::write(
        sample.assets.join("config.yaml"),
        "connection:\n  api-key: private-placeholder\n",
    )
    .unwrap();
    let result = sample.run();
    assert_eq!(result.status.code(), Some(1));
    assert!(!String::from_utf8_lossy(&result.stderr).contains("private-placeholder"));
    assert!(!sample.output.exists());
}

#[test]
fn unknown_object_extensions_and_trailing_bytes_are_not_decoded() {
    for raw in [
        &[0xd4u8, 0x7e, 0xc0][..],
        &[0x80, 0xc0],
        &[0x81, 0xa1, 0x61, 0xc1],
    ] {
        let sample = Copy::new();
        Connection::open(&sample.path)
            .unwrap()
            .execute(
                "INSERT INTO checkpoints(thread_id,checkpoint_ns,checkpoint_id,type,checkpoint)
        VALUES('thread','','id','msgpack',?)",
                params![raw],
            )
            .unwrap();
        sample.reject();
    }
}

#[test]
fn a_separate_destination_never_overwrites_existing_data() {
    let sample = Copy::new();
    fs::create_dir(&sample.output).unwrap();
    let note = sample.output.join("retained");
    fs::write(&note, b"retain").unwrap();
    assert_eq!(sample.run().status.code(), Some(1));
    assert_eq!(fs::read(note).unwrap(), b"retain");
}
#[test]
fn a_second_name_cannot_turn_the_service_database_into_a_backup() {
    let sample = Copy::new();
    fs::hard_link(&sample.path, sample.path.with_file_name("zeek.db")).unwrap();
    sample.reject();
}
#[test]
fn duplicate_metadata_is_not_trusted() {
    let sample = Copy::new();
    Connection::open(&sample.path)
        .unwrap()
        .execute(
            "INSERT INTO zeek_service_meta(key,value_json,version)
            SELECT key,value_json,version FROM zeek_service_meta WHERE key='framework_versions'",
            [],
        )
        .unwrap();
    sample.reject();
}
#[test]
fn unknown_business_tables_are_never_silently_lost() {
    let sample = Copy::new();
    Connection::open(&sample.path)
        .unwrap()
        .execute("CREATE TABLE next_application_events(id TEXT)", [])
        .unwrap();
    sample.reject();
}
#[test]
fn no_partial_export_when_a_blob_fails_to_authenticate() {
    let sample = Copy::new();
    let sha = hex::encode(Sha256::digest(b"test"));
    fs::create_dir(sample.assets.join("blobs")).unwrap();
    fs::write(sample.assets.join("blobs").join(&sha), b"lost").unwrap();
    let record = json!({"id":"artifact_one","status":"ready","digest":format!("sha256:{sha}"),"byte_length":4});
    Connection::open(&sample.path)
        .unwrap()
        .execute(
            "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES('artifact_one',?)",
            [record.to_string()],
        )
        .unwrap();
    sample.reject();
}
#[test]
fn references_stay_opaque_across_export() {
    let sample = Copy::new();
    let raw =
        br#"{"mcpServers":{"demo":{"headers":{"Authorization":"Bearer $TEST_SESSION_KEY"}}}}"#;
    fs::write(sample.assets.join("mcp.json"), raw).unwrap();
    sample.publish();
    let object = sample
        .output
        .join("objects")
        .join(hex::encode(Sha256::digest(raw)));
    assert_eq!(fs::read(object).unwrap(), raw);
}
#[test]
fn inline_process_environment_values_block_export() {
    let sample = Copy::new();
    fs::write(
        sample.assets.join("mcp.json"),
        br#"{"demo":{"env":{"EXAMPLE":"unexpected"}}}"#,
    )
    .unwrap();
    sample.reject();
}
#[test]
fn a_stopped_copy_under_an_assets_subtree_is_rejected() {
    let mut sample = Copy::new();
    let inside = sample.assets.join("metadata.db");
    fs::rename(&sample.path, &inside).unwrap();
    sample.path = inside;
    sample.reject();
}
#[test]
fn a_statement_from_a_source_never_executes_as_a_view() {
    let sample = Copy::new();
    Connection::open(&sample.path)
        .unwrap()
        .execute("CREATE VIEW lookalike AS SELECT 1", [])
        .unwrap();
    sample.reject();
}
#[test]
fn a_compact_manifest_cannot_omit_a_referenced_chunk() {
    let sample = Copy::new();
    let db = Connection::open(&sample.path).unwrap();
    let raw = [0x80u8];
    let reference = Sha256::new()
        .chain_update(b"msgpack\0")
        .chain_update(raw)
        .finalize();
    let mut manifest = b"\x93\xa7msgpack\x01\x91\xc4\x20".to_vec();
    manifest.extend(Sha256::digest(raw));
    db.execute(
        "INSERT INTO zeek_checkpoint_payloads(digest,manifest,refs) VALUES(?,?,1)",
        params![reference.as_slice(), manifest],
    )
    .unwrap();
    db.execute(
        "INSERT INTO checkpoints(thread_id,checkpoint_ns,checkpoint_id,type,checkpoint)
        VALUES('thread','','id','zeek-checkpoint/1',?)",
        [reference.as_slice()],
    )
    .unwrap();
    drop(db);
    sample.reject();
}

#[test]
fn preserves_the_original_binary64_measurement_in_checkpoint_metadata() {
    let sample = Copy::new();
    let db = Connection::open(&sample.path).unwrap();
    db.execute(
        "INSERT INTO checkpoints(thread_id,checkpoint_ns,checkpoint_id,type,checkpoint,metadata)
        VALUES('thread','','id','msgpack',x'80',?)",
        [r#"{"duration_ms":187.00000015087426}"#],
    )
    .unwrap();
    drop(db);
    sample.publish();
    let archived = fs::read_to_string(sample.output.join("checkpoints.ndjson")).unwrap();
    assert!(archived.contains(r#""duration_ms":187.00000015087426"#));
}

fn restored_activity(recorded: u64) -> Value {
    let sample = Copy::revision(19);
    let db = Connection::open(&sample.path).unwrap();
    db.execute_batch(
        "INSERT INTO zeek_workspaces(id,canonical_root,root_identity,location_epoch)
        VALUES('project','/missing','{\"device\":0,\"inode\":1}',3);
    INSERT INTO zeek_hyper_work_items(id,management_state,workspace_id,objective_id,input_revision)
        VALUES('task','managed','project','goal',1);
    INSERT INTO zeek_hyper_assignments(work_item_id,run_id,generation,status)
        VALUES('task','run',1,'active');
    INSERT INTO zeek_hyper_target_resolutions(objective_id,input_revision,work_item_id,workspace)
        VALUES('goal',1,'task','{\"location_epoch\":1}');
    INSERT INTO zeek_hyper_workspace_reports(work_item_id,run_id,generation,created_at,kind)
        VALUES('task','run',1,datetime('now'),'result');",
    )
    .unwrap();
    db.execute(
        "UPDATE zeek_hyper_target_resolutions SET workspace=json_object('location_epoch',?)",
        [recorded],
    )
    .unwrap();
    drop(db);
    sample.publish();
    let manifest: Value =
        serde_json::from_slice(&fs::read(sample.output.join("manifest.json")).unwrap()).unwrap();
    manifest["entities"]["counts"]["zeek_workspace_profile_checks"].clone()
}

#[test]
fn ignores_obsolete_work_after_the_workspace_changes_location() {
    assert_eq!(restored_activity(1), 0);
}

#[test]
fn retains_activity_at_the_current_workspace_location() {
    assert_eq!(restored_activity(3), 1);
}

#[test]
fn an_unrecognized_generated_column_blocks_publication() {
    let sample = Copy::new();
    let db = Connection::open(&sample.path).unwrap();
    db.execute(
        "ALTER TABLE zeek_workspaces ADD COLUMN computed AS (length(id))",
        [],
    )
    .unwrap();
    drop(db);
    sample.reject();
}
