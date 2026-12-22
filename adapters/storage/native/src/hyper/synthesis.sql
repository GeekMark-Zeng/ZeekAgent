CREATE TABLE zeek_hyper_synthesis(
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_revision INTEGER NOT NULL,
    input_id TEXT NOT NULL REFERENCES zeek_hyper_inputs(id),
    scope_json TEXT NOT NULL CHECK(json_type(scope_json)='array'),
    state_json TEXT NOT NULL CHECK(json_type(state_json)='object'),
    review_id TEXT NOT NULL UNIQUE,
    job_id TEXT,
    materials_digest TEXT,
    PRIMARY KEY(objective_id,input_revision)
) STRICT;
