//! Frozen v1 review format. Reproduce an earlier, internally consistent
//! candidate missing its policies using only the private exercise directory.
use super::*;
use rusqlite::Connection;
use rusqlite::types::ValueRef;
use sha2::{Digest, Sha256};

fn frame(sha: &mut Sha256, tag: u8, bytes: &[u8]) {
    sha.update([tag]);
    sha.update((bytes.len() as u64).to_be_bytes());
    sha.update(bytes);
}

fn projection(db: &Connection) -> rusqlite::Result<String> {
    let mut hash = Sha256::new();
    let mut tables = db.prepare(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'
            AND sql NOT LIKE 'CREATE VIRTUAL TABLE%' AND name NOT IN
            ('zeek_backup_review','zeek_history_rows','zeek_history_chunks','zeek_history_transfer',
             'zeek_cutover','zeek_cutover_history') ORDER BY name",
    )?;
    for table in tables.query_map([], |r| r.get::<_, String>(0))? {
        let table = table?;
        assert!(
            table
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_')
        );
        frame(&mut hash, b'T', table.as_bytes());
        let mut query = db.prepare(&format!("SELECT * FROM \"{table}\" NOT INDEXED"))?;
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            hash.update(b"R");
            for column in 0..row.as_ref().column_count() {
                match row.get_ref(column)? {
                    ValueRef::Null => hash.update(b"N"),
                    ValueRef::Integer(n) => frame(&mut hash, b'I', &n.to_be_bytes()),
                    ValueRef::Real(n) => frame(&mut hash, b'F', &n.to_bits().to_be_bytes()),
                    ValueRef::Text(s) => frame(&mut hash, b'S', s),
                    ValueRef::Blob(b) => frame(&mut hash, b'B', b),
                }
            }
        }
    }
    Ok(hex::encode(hash.finalize()))
}

pub(super) fn omit_policies(e: &mut Exercise, binding: Option<&str>) -> Option<String> {
    old_review(e, binding, "DELETE FROM zeek_hyper_intake", 2)
}

pub(super) fn lose_revision(e: &mut Exercise) {
    old_review(
        e,
        None,
        "UPDATE zeek_hyper_intake SET version=1 WHERE intake='inherit'",
        1,
    );
}

pub(super) fn lose_choice(e: &mut Exercise) {
    old_review(e, None, "UPDATE zeek_hyper_config SET model_ref=NULL", 1);
}

pub(super) fn omit_user_catalog(e: &mut Exercise, binding: Option<&str>) -> Option<String> {
    let first = old_review(
        e,
        binding,
        "DELETE FROM zeek_model_bindings WHERE scope=''",
        2,
    );
    let second = old_review(
        e,
        first.as_deref(),
        "DELETE FROM zeek_provider_versions WHERE provider_id IN
           (SELECT id FROM zeek_providers WHERE workspace_id IS NULL)",
        1,
    );
    old_review(
        e,
        second.as_deref(),
        "DELETE FROM zeek_providers WHERE workspace_id IS NULL",
        1,
    )
}

pub(super) fn plain_reference(e: &mut Exercise) {
    old_review(
        e,
        None,
        "UPDATE zeek_hyper_config SET model_ref='second/test-model'",
        1,
    );
}

pub(super) fn replace_owner(e: &mut Exercise) {
    old_review(e, None, "UPDATE zeek_hyper_config SET model_ref='zeek.coordinator/1' || char(10) ||
        json_object('model_ref','second/test-model','provider_id',(SELECT id FROM zeek_providers WHERE source_key='first'))",
        1);
}

fn old_review(
    e: &mut Exercise,
    binding: Option<&str>,
    change: &str,
    affected: usize,
) -> Option<String> {
    let root = e.case._directory.path();
    assert!(e.case.target.starts_with(root) && e.source.starts_with(root));
    let mut db = Connection::open(e.case.target.join("native.sqlite3")).unwrap();
    let tx = db.transaction().unwrap();
    let original: String = tx
        .query_row(
            "SELECT review_json FROM zeek_history_transfer WHERE review_digest=?",
            [&e.review],
            |row| row.get(0),
        )
        .unwrap();
    let before = projection(&tx).unwrap();
    assert!(original.contains(&before));
    assert_eq!(tx.execute(change, []).unwrap(), affected);
    let report = original.replace(&before, &projection(&tx).unwrap());
    let review = hex::encode(Sha256::digest(&report));
    tx.execute(
        "UPDATE zeek_history_transfer SET review_json=?,review_digest=?",
        [&report, &review],
    )
    .unwrap();
    let previous = binding.map(|hash| {
        let bytes: String = tx.query_row(
            "SELECT binding FROM zeek_cutover WHERE digest=? AND first_write IS NULL AND first_effect IS NULL",
            [hash], |row| row.get(0),
        ).unwrap();
        let pair = bytes.replace(&e.review, &review);
        let digest = hex::encode(Sha256::digest(&pair));
        tx.execute("UPDATE zeek_cutover SET binding=?,digest=?", [&pair, &digest]).unwrap();
        tx.execute("UPDATE zeek_cutover_history SET binding_digest=?", [&digest]).unwrap();
        let marker = fs::read_to_string(e.marker()).unwrap();
        assert!(marker.contains(hash));
        fs::write(e.marker(), marker.replace(hash, &digest)).unwrap();
        digest
    });
    tx.commit().unwrap();
    e.review = review;
    previous
}
