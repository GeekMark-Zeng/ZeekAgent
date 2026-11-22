"""Extract only relative file paths and immutable version references from native receipts."""

import sqlite3
from collections import defaultdict

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.hyper_restore import HyperRestoreFileVersion

# Keep both recovery queries on the same native ownership chain. The session/ordinal,
# turn/created_at and owner/logical_key indexes also exist in historical databases.
NATIVE_BINDINGS = """
    WITH bindings AS (
        SELECT work_item_id AS item, run_id FROM zeek_hyper_assignments
        UNION
        SELECT w.id, r.id FROM zeek_hyper_work_items w
          CROSS JOIN zeek_turns t ON t.session_id=w.session_id
          CROSS JOIN zeek_runs r ON r.turn_id=t.id AND r.session_id=w.session_id
         WHERE w.session_id IS NOT NULL
           AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=w.id
    )
"""
FILE_VERSIONS = (
    NATIVE_BINDINGS
    + """
        , versions AS (
            SELECT b.item, json_extract(f.value,'$.path') AS path, o.id AS receipt_id, o.run_id,
                   json_extract(o.snapshot_json,'$.generation') AS generation,
                   json_extract(f.value,'$.after_state.digest') AS digest,
                   json_extract(o.snapshot_json,'$.updated_at') AS stamp
              FROM bindings b CROSS JOIN zeek_hyper_work_items w ON w.id=b.item
              JOIN zeek_workspaces s ON s.id=w.workspace_id
              CROSS JOIN zeek_operations o ON o.owner_key='run:'||b.run_id AND o.run_id=b.run_id
              JOIN json_each(o.snapshot_json, '$.normalized_action.changes') f
             WHERE o.status='succeeded'
               AND json_extract(o.snapshot_json,'$.target.workspace_id')=s.id
               AND json_extract(o.snapshot_json,'$.target.root_path')=s.canonical_root
               AND (json_extract(f.value,'$.after_state.kind')='file'
                    OR (json_type(f.value,'$.after_state')='null'
                        AND json_extract(f.value,'$.before_state.kind')='file'))
            UNION ALL
            SELECT work_item_id,path,id,run_id,generation,digest,updated_at
              FROM zeek_hyper_output_publications
        )
        SELECT * FROM versions ORDER BY item,path,stamp,receipt_id
"""
)


def recorded_outputs(db: sqlite3.Connection) -> dict[str, dict[str, HyperRestoreFileVersion]]:
    result: dict[str, dict[str, HyperRestoreFileVersion]] = defaultdict(dict)
    for row in db.execute(FILE_VERSIONS):
        path = validate_snapshot_path(row["path"])
        result[row["item"]][path] = HyperRestoreFileVersion(
            receipt_id=row["receipt_id"],
            run_id=row["run_id"],
            generation=row["generation"],
            digest=row["digest"],
        )
    return result
