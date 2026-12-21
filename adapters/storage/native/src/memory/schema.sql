CREATE TABLE zeek_memory_owner(
    id INTEGER PRIMARY KEY CHECK(id=1),
    user_id TEXT NOT NULL CHECK(length(user_id)>0)
) STRICT;
INSERT INTO zeek_memory_owner(id,user_id) VALUES(1,'user_'||lower(hex(randomblob(16))));

-- The fact and its derived projections commit in a single transaction.
CREATE TABLE zeek_memory_catalog(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL CHECK(scope IN ('user','workspace','coordination')),
    scope_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version>0),
    deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),
    status TEXT NOT NULL CHECK(status IN ('active','superseded','expired')),
    source_digest TEXT,
    fingerprint TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE INDEX ix_memory_scope ON zeek_memory_catalog(scope,scope_id,deleted,id);
CREATE INDEX ix_memory_duplicate ON zeek_memory_catalog(scope,scope_id,fingerprint,status);
CREATE VIRTUAL TABLE zeek_memory_search USING fts5(tokens,content='',contentless_delete=1,
    tokenize='unicode61 remove_diacritics 2');

CREATE TABLE zeek_memory_suppressions(
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    source_digest TEXT,
    content_fingerprint TEXT NOT NULL
) STRICT;
CREATE INDEX ix_suppressed_source ON zeek_memory_suppressions(scope,scope_id,source_digest);
CREATE INDEX ix_suppressed_content ON zeek_memory_suppressions(scope,scope_id,content_fingerprint);

CREATE TABLE zeek_memory_origins(
    memory_id TEXT PRIMARY KEY REFERENCES zeek_memory_catalog(id),
    epoch TEXT NOT NULL,
    input_id TEXT NOT NULL,
    objective_id TEXT NOT NULL,
    input_revision INTEGER NOT NULL,
    input_digest TEXT NOT NULL,
    content_digest TEXT NOT NULL,
    model_ref TEXT,
    fingerprint TEXT,
    proposed INTEGER NOT NULL CHECK(proposed IN (0,1))
) STRICT;
CREATE INDEX ix_preference_source ON zeek_memory_origins(input_id,memory_id);

-- Synchronous semantic queries are external effects without a public job.
-- Store no plaintext prompt, memory body, remote response or credential.
CREATE TABLE zeek_memory_queries(
    id TEXT PRIMARY KEY,
    epoch TEXT NOT NULL,
    scope_digest TEXT NOT NULL,
    binding TEXT NOT NULL,
    credential_revision INTEGER NOT NULL CHECK(credential_revision>=0),
    request_digest TEXT NOT NULL,
    admitted_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('unknown','failed','succeeded')),
    response_digest TEXT,
    usage_json TEXT CHECK(json_type(usage_json)='object')
) STRICT;
CREATE TABLE zeek_memory_receipts(
    action_digest TEXT PRIMARY KEY,
    request_digest TEXT NOT NULL,
    memory_id TEXT NOT NULL REFERENCES zeek_memory_catalog(id)
) STRICT;
CREATE TABLE zeek_memory_embeddings(
    id TEXT NOT NULL REFERENCES zeek_memory_catalog(id),
    version INTEGER NOT NULL,
    binding TEXT NOT NULL,
    embedding TEXT NOT NULL CHECK(json_type(embedding)='array'),
    PRIMARY KEY(id,binding)
) STRICT;

CREATE TRIGGER zeek_memory_insert AFTER INSERT ON zeek_memory_catalog BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('memory',NEW.id,NEW.scope,NEW.scope_id,NEW.id,0,NEW.deleted,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_memory_update AFTER UPDATE OF version ON zeek_memory_catalog BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('memory',NEW.id,NEW.scope,NEW.scope_id,NEW.id,0,NEW.deleted,NEW.snapshot_json);
    DELETE FROM zeek_memory_embeddings WHERE id=NEW.id;
END;

CREATE TABLE zeek_memory_job_steps(
    job_id TEXT NOT NULL REFERENCES zeek_jobs(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    items_indexed INTEGER NOT NULL CHECK(items_indexed>=0),
    items_skipped INTEGER NOT NULL CHECK(items_skipped>=0),
    usage_json TEXT NOT NULL CHECK(json_type(usage_json)='object'),
    proposals TEXT CHECK(json_type(proposals)='array'),
    PRIMARY KEY(job_id,ordinal)
) STRICT;
CREATE TRIGGER zeek_memory_job_insert AFTER INSERT ON zeek_jobs
WHEN NEW.kind IN ('memory_extraction','index_rebuild') BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('memory_job',NEW.id,NEW.kind,
        coalesce(json_extract(NEW.payload_json,'$.index_name'),json_extract(NEW.payload_json,'$.session_id')),
        printf('%020d',NEW.ordinal),0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_memory_job_update AFTER UPDATE OF version ON zeek_jobs
WHEN NEW.kind IN ('memory_extraction','index_rebuild') BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('memory_job',NEW.id,NEW.kind,
        coalesce(json_extract(NEW.payload_json,'$.index_name'),json_extract(NEW.payload_json,'$.session_id')),
        printf('%020d',NEW.ordinal),0,0,NEW.snapshot_json);
    UPDATE zeek_memory_job_steps SET proposals=NULL WHERE job_id=NEW.id
        AND NEW.status IN ('succeeded','failed','cancelled');
    DELETE FROM zeek_retention_pins WHERE owner_kind='job' AND owner_id=NEW.id
        AND NEW.status IN ('succeeded','failed','cancelled') AND reason='Frozen automatic extraction source';
END;
