"""Additive indexes bound foreign-key checks without changing the stored data format."""

from sqlalchemy import Index

from zeekagent.adapters.storage.internal.persistence.compression_tables import compression_previews
from zeekagent.adapters.storage.internal.persistence.fork_tables import (
    copy_snapshot_cursors,
    fork_anchors,
)
from zeekagent.adapters.storage.internal.persistence.tables import list_snapshots, page_cursors

CLEANUP_INDEXES = (
    Index("ix_zeek_fork_anchors_snapshot_id", fork_anchors.c.snapshot_id),
    Index("ix_zeek_copy_snapshot_cursors_snapshot_id", copy_snapshot_cursors.c.snapshot_id),
    Index("ix_zeek_compression_previews_artifact_id", compression_previews.c.artifact_id),
    Index("ix_zeek_list_snapshots_expiry", list_snapshots.c.expires_at),
    Index("ix_zeek_page_cursors_owner", page_cursors.c.snapshot_id),
)
