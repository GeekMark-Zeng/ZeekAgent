-- Content is published only after the source file has been committed and verified.
CREATE TABLE zeek_configuration_defaults(
    id INTEGER PRIMARY KEY CHECK(id=1),
    settings TEXT NOT NULL CHECK(json_type(settings)='object')
) STRICT;
INSERT INTO zeek_configuration_defaults(id,settings) SELECT 1,body FROM zeek_settings WHERE id=1;
CREATE TABLE zeek_configuration_sources(
    scope TEXT PRIMARY KEY,
    location_epoch INTEGER NOT NULL,
    digest TEXT NOT NULL,
    inherited_digest TEXT NOT NULL,
    layer_json TEXT NOT NULL CHECK(json_type(layer_json)='object'),
    view_json TEXT NOT NULL CHECK(json_type(view_json)='object')
) STRICT;
CREATE TABLE zeek_configuration_pending(
    id TEXT PRIMARY KEY,
    epoch TEXT NOT NULL,
    sealed BLOB NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE zeek_configuration_claims(
    scope TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES zeek_configuration_pending(id) ON DELETE CASCADE
) STRICT;
