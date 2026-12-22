-- Only explicitly addressed, currently eligible private executions may be
-- adopted. The planning model never receives a private task's history.
CREATE TABLE zeek_hyper_reference_pins(
    request_id TEXT NOT NULL,
    reference TEXT NOT NULL,
    candidates_json TEXT NOT NULL CHECK(json_type(candidates_json)='array'),
    PRIMARY KEY(request_id,reference)
) STRICT;
CREATE TABLE zeek_hyper_adoptions(
    resolution_id TEXT PRIMARY KEY REFERENCES zeek_hyper_targets(id),
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    run_id TEXT NOT NULL,
    source_version TEXT NOT NULL,
    selected_version INTEGER NOT NULL,
    task_id TEXT,
    state TEXT NOT NULL CHECK(state IN ('selected','accepted','released')),
    detail_json TEXT NOT NULL CHECK(json_type(detail_json)='object')
) STRICT;
CREATE UNIQUE INDEX ix_ha_candidate ON zeek_hyper_adoptions(run_id) WHERE state='selected';
CREATE UNIQUE INDEX ix_ha_live ON zeek_hyper_adoptions(run_id)
    WHERE state='accepted' AND json_type(detail_json,'$.effective')='object';
CREATE INDEX ix_ha_task ON zeek_hyper_adoptions(task_id);
