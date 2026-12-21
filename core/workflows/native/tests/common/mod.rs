use serde_json::Value;
use std::{path::Path, sync::OnceLock};

pub fn document() -> Value {
    static EXAMPLE: OnceLock<Value> = OnceLock::new();
    EXAMPLE
        .get_or_init(|| {
            let path = Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../../contracts/api/openapi/openapi.json");
            let spec: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
            spec["components"]["schemas"]["WorkflowDocument"]["examples"][0].clone()
        })
        .clone()
}
