use super::Entry;
use serde_json::{Value, json};

pub const MODULE_TOOLS: &[&str] = &[
    "configure_module_pipeline",
    "get_module_pipeline",
    "publish_module_delivery",
    "accept_module_delivery",
    "repair_module_deliveries",
];

fn list(item: &Value, max: u64) -> Value {
    json!({"type":"array","items":item,"uniqueItems":true,"maxItems":max})
}

fn plan(id: &Value) -> Value {
    let text = json!({"type":"string","minLength":1,"maxLength":4096});
    let ids = list(id, 64);
    let paths = list(&text, 256);
    let mut files = paths.clone();
    files["minItems"] = json!(1);
    files["description"] =
        json!("Exact workspace-relative files with '/' separators. No directories or globs.");
    let mut criteria = list(&text, 64);
    criteria["minItems"] = json!(1);
    let module = json!({"type":"object","additionalProperties":false,"required":[
        "id","owner_key","objective","files","acceptance_criteria","parallel_notes"
    ],"properties":{
        "id":id,"owner_key":id,"objective":text,"files":files,"acceptance_criteria":criteria,
        "parallel_notes":text,"depends_on":ids,"dependency_notes":{"type":"string","maxLength":4096},
        "interface_contract":{"type":"string","maxLength":4096}
    }});
    let edge = json!({"type":"object","additionalProperties":false,"required":["id","source","target","kind","contract"],
        "properties":{"id":id,"source":id,"target":id,"kind":{"enum":["call","data","shared_state"]},"contract":text}});
    let cmd = json!({"type":["object","null"],"additionalProperties":false,
        "properties":{"program":text,"argv":{"type":"array","items":{"type":"string"},"maxItems":256},
           "cwd":text,"input_paths":paths,"timeout_seconds":{"type":["integer","null"],"minimum":1},
           "command":{"type":["string","null"],"maxLength":32768},"shell":{"enum":["default","powershell","cmd","bash","sh"]}}});
    let check = json!({"type":"object","additionalProperties":false,"required":["name","stage","instructions"],
        "properties":{"name":id,"stage":{"enum":["review","lint","test"]},"instructions":{"type":"string","minLength":1,
            "maxLength":32768},"enabled":{"type":"boolean"},"required":{"type":"boolean"},"paths":paths,
            "template_ref":{"type":["string","null"],"minLength":1,"maxLength":512},
            "requires_process":{"type":"boolean"},"executor":{"enum":["worker","command"]},"command":cmd,
            "outcome_requirements":{"type":"array","items":{"type":"object"},"maxItems":40},
            "coverage_requirements":{"type":"array","items":{"type":"object"},"maxItems":12}
    }});
    let scope = json!({"type":"object","additionalProperties":false,"required":["id","level","module_ids","check"],
       "properties":{"id":id,"level":{"enum":["module","group","overall"]},"module_ids":ids,"check":check,
       "requirement_ids":ids,"relationship_ids":ids,"input_paths":list(&text,1024)}});
    json!({"type":"object","additionalProperties":false,"required":["design_summary","requirements","modules"],
       "properties":{"design_summary":text,"requirements":{"type":"object","propertyNames":id,
           "additionalProperties":text,"minProperties":1,"maxProperties":64},
           "modules":{"type":"array","items":module,"minItems":1,"maxItems":64},
           "relationships":list(&edge,128),"scopes":list(&scope,128),"non_goals":list(&text,64)}})
}

pub(super) fn catalog() -> Vec<Entry> {
    let id = json!({"type":"string","pattern":"^[a-zA-Z0-9_-]{1,64}$"});
    let revision = json!({"type":"integer","minimum":1});
    let mut selected = list(&id, 64);
    selected["minItems"] = json!(1);
    vec![
        Entry::new(
            "configure_module_pipeline",
            "Plan exact file owners ('main' or an assignment owner_key), dependencies and mandatory verification. Link all requirements and relationships to required scopes.",
            json!({"plan":plan(&id),"expected_revision":{"type":["integer","null"],"minimum":1}}),
            &["plan"],
        ),
        Entry::new(
            "get_module_pipeline",
            "Inspect versions, coverage and independent checks. Retry only selected failed checks.",
            json!({"retry_check_ids":list(&id,16)}),
            &[],
        ),
        Entry::new(
            "publish_module_delivery",
            "Record the current exact module files and a concise account of what changed.",
            json!({"module_id":id,"summary":{"type":"string","minLength":1,"maxLength":32768}}),
            &["module_id", "summary"],
        ),
        Entry::new(
            "accept_module_delivery",
            "Accept this exact integrated version after its required local checks pass.",
            json!({"module_id":id,"version":revision}),
            &["module_id", "version"],
        ),
        Entry::new(
            "repair_module_deliveries",
            "Return failed work to its original owner with focused feedback.",
            json!({"module_ids":selected,"feedback":{"type":"string","minLength":1,"maxLength":16384}}),
            &["module_ids", "feedback"],
        ),
    ]
}
