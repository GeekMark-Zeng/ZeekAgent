//! Index reviewed HTTP operations once. Publish only registered operations, so
//! declarations cannot accidentally grant an unimplemented capability.

use std::collections::{BTreeMap, BTreeSet};

use jsonschema::Validator;
use serde_json::{Value, json};
use zeekagent_domain::Call;
use zeekagent_storage::{Error, Result};

pub const CONTRACT: &str = include_str!("../../../../contracts/api/openapi/openapi.json");

pub struct Catalog {
    paths: matchit::Router<BTreeMap<String, Operation>>,
    pub implemented: Vec<String>,
    pub surface: Value,
    pub openapi: Value,
}

pub struct Operation {
    pub id: String,
    pub idempotent: bool,
    pub versioned: bool,
    body: Option<Validator>,
    required: bool,
    query: BTreeMap<String, Parameter>,
}

struct Parameter {
    required: bool,
    schema: Value,
}

fn catalog_error(issue: &str, operation: &str) -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        &format!("{issue} in the built-in API contract for {operation}."),
    )
}

fn definition<'a>(doc: &'a Value, value: &'a Value) -> Result<&'a Value> {
    if let Some(pointer) = value["$ref"].as_str() {
        doc.pointer(pointer.strip_prefix('#').ok_or_else(Error::unavailable)?)
            .ok_or_else(Error::unavailable)
    } else {
        Ok(value)
    }
}

// Retain only reachable schema definitions. Compiling the entire OpenAPI
// document once for every route scales quadratically with the operation count.
fn collect(doc: &Value, schema: &Value, defs: &mut Value) -> Result<()> {
    if let Some(reference) = schema.get("$ref").and_then(Value::as_str) {
        let id = reference
            .strip_prefix("#/components/schemas/")
            .ok_or_else(Error::unavailable)?;
        if defs.get(id).is_none() {
            let target = definition(doc, schema)?;
            defs[id] = target.clone();
            collect(doc, target, defs)?;
        }
    }
    match schema {
        Value::Object(map) => {
            for (name, field) in map {
                // An example workflow contains a second schema with its own
                // local references. Only actual subschemas belong to the API.
                match name.as_str() {
                    "properties" | "patternProperties" | "dependentSchemas" | "$defs"
                    | "definitions" => {
                        if let Some(fields) = field.as_object() {
                            for entry in fields.values() {
                                collect(doc, entry, defs)?;
                            }
                        }
                    }
                    "items"
                    | "additionalProperties"
                    | "additionalItems"
                    | "propertyNames"
                    | "allOf"
                    | "anyOf"
                    | "oneOf"
                    | "not"
                    | "if"
                    | "then"
                    | "else"
                    | "contains"
                    | "prefixItems"
                    | "unevaluatedProperties"
                    | "unevaluatedItems"
                    | "contentSchema" => collect(doc, field, defs)?,
                    _ => {}
                }
            }
        }
        Value::Array(items) => {
            for field in items {
                collect(doc, field, defs)?;
            }
        }
        _ => {}
    }
    Ok(())
}

fn compile(doc: &Value, schema: &Value) -> Result<Validator> {
    let mut defs = json!({});
    collect(doc, schema, &mut defs)?;
    let check = json!({"components":{"schemas":defs},"allOf":[schema]});
    jsonschema::options()
        .with_draft(jsonschema::Draft::Draft202012)
        .build(&check)
        .map_err(|_| Error::unavailable())
}

impl Catalog {
    pub fn load(registered: &[&[&str]]) -> Result<Self> {
        let mut required = BTreeSet::new();
        for list in registered {
            for id in *list {
                if !required.insert(*id) {
                    return Err(catalog_error("Duplicate operation", id));
                }
            }
        }
        let mut doc: Value = serde_json::from_str(CONTRACT)?;
        let mut public = json!({});
        let mut paths = matchit::Router::new();
        let mut implemented = vec![];
        let mut inventory = vec![];
        for (path, item) in doc["paths"].as_object().ok_or_else(Error::unavailable)? {
            let mut routes = BTreeMap::new();
            for (verb, entry) in item.as_object().ok_or_else(Error::unavailable)? {
                let Some(id) = entry["operationId"].as_str() else {
                    continue;
                };
                let method = verb.to_ascii_uppercase();
                let mut operation = Operation {
                    id: id.into(),
                    idempotent: false,
                    versioned: false,
                    body: None,
                    required: false,
                    query: BTreeMap::new(),
                };
                if required.remove(id) {
                    for original in [item, entry]
                        .iter()
                        .flat_map(|source| source["parameters"].as_array().into_iter().flatten())
                    {
                        let field = definition(&doc, original)?;
                        let name = field["name"].as_str().ok_or_else(Error::unavailable)?;
                        match field["in"].as_str() {
                            Some("header") if name.eq_ignore_ascii_case("idempotency-key") => {
                                operation.idempotent = true
                            }
                            Some("header") if name.eq_ignore_ascii_case("if-match") => {
                                operation.versioned = true
                            }
                            Some("query") => {
                                let mut schema = definition(&doc, &field["schema"])?.clone();
                                if let Some(inner) = schema["anyOf"]
                                    .as_array()
                                    .and_then(|list| list.iter().find(|i| i["type"] != "null"))
                                {
                                    schema = inner.clone();
                                }
                                operation.query.insert(
                                    name.into(),
                                    Parameter {
                                        required: field["required"] == true,
                                        schema,
                                    },
                                );
                            }
                            _ => {}
                        }
                    }
                    if let Some(body) = entry.get("requestBody") {
                        let body = definition(&doc, body)?;
                        if let Some(schema) = body.pointer("/content/application~1json/schema") {
                            operation.body =
                                Some(compile(&doc, schema).map_err(|_| {
                                    catalog_error("Unsupported request schema", id)
                                })?);
                            operation.required = body["required"] == true;
                        }
                    }
                    inventory.push(json!({"method":method,"path":path,"id":id}));
                    implemented.push(id.to_string());
                    public[path][verb] = entry.clone();
                }
                routes.insert(method, operation);
            }
            paths
                .insert(path.clone(), routes)
                .map_err(|_| Error::unavailable())?;
        }
        if let Some(missing) = required.first() {
            return Err(catalog_error("Contract operation not found", missing));
        }
        implemented.sort_unstable();
        doc["paths"] = public;
        Ok(Self {
            paths,
            implemented,
            surface: json!({"operations":inventory}),
            openapi: doc,
        })
    }

    pub fn resolve(&self, path: &str, method: &str) -> Result<(&Operation, Call)> {
        let matching = self.paths.at(path).map_err(|_| Error::missing())?;
        let op = matching
            .value
            .get(method)
            .ok_or_else(|| Error::new(405, "invalid_request", "Method not allowed."))?;
        if self.implemented.binary_search(&op.id).is_err() {
            return Err(Error::new(
                501,
                "dependency_unavailable",
                "This operation is not available in the native build.",
            ));
        }
        let mut call = Call::new(&op.id);
        for (name, raw) in matching.params.iter() {
            let text = percent_encoding::percent_decode_str(raw)
                .decode_utf8()
                .map_err(|_| Error::invalid("Invalid path parameter."))?;
            if text.is_empty()
                || text.len() > 4096
                || text.contains(['/', '\\', '\0'])
                || matches!(text.as_ref(), "." | "..")
            {
                return Err(Error::invalid("Invalid path parameter."));
            }
            call.path.insert(name.to_owned(), text.into_owned());
        }
        Ok((op, call))
    }
}

impl Operation {
    pub fn parameters(&self, call: &mut Call, query: &str) -> Result<()> {
        for (key, raw) in url::form_urlencoded::parse(query.as_bytes()) {
            if call.query.contains_key(key.as_ref()) {
                return Err(Error::invalid("Query parameters cannot be repeated."));
            }
            let mut value = raw.into_owned();
            if let Some(param) = self.query.get(key.as_ref()) {
                let schema = &param.schema;
                let bad = || Error::new(422, "invalid_request", "Invalid query parameter.");
                match schema["type"].as_str() {
                    Some("integer") => {
                        let num = value.parse::<i64>().map_err(|_| bad())?;
                        if num < schema["minimum"].as_i64().unwrap_or(i64::MIN)
                            || num > schema["maximum"].as_i64().unwrap_or(i64::MAX)
                        {
                            return Err(bad());
                        }
                    }
                    Some("boolean") => {
                        value = match value.to_ascii_lowercase().as_str() {
                            "true" | "1" | "yes" | "on" | "t" | "y" => "true",
                            "false" | "0" | "no" | "off" | "f" | "n" => "false",
                            _ => return Err(bad()),
                        }
                        .into()
                    }
                    _ => {
                        let len = value.chars().count() as u64;
                        if schema["enum"]
                            .as_array()
                            .is_some_and(|options| !options.iter().any(|v| v == &value))
                            || len < schema["minLength"].as_u64().unwrap_or(0)
                            || len > schema["maxLength"].as_u64().unwrap_or(32768)
                        {
                            return Err(bad());
                        }
                    }
                }
            }
            call.query.insert(key.into_owned(), value);
        }
        if self
            .query
            .iter()
            .any(|(name, p)| p.required && !call.query.contains_key(name))
        {
            return Err(Error::new(
                422,
                "invalid_request",
                "Missing query parameter.",
            ));
        }
        Ok(())
    }

    pub fn validate(&self, value: &Value) -> Result<()> {
        if self.required && value.is_null()
            || self.body.as_ref().is_some_and(|s| !s.is_valid(value))
        {
            return Err(Error::new(
                422,
                "invalid_request",
                "The request does not satisfy its schema.",
            ));
        }
        if self.id == "patchServiceSettings"
            && let Some(items) = value["allowed_origins"].as_array()
            && !items
                .iter()
                .all(|item| item.as_str().is_some_and(super::access::valid_origin))
        {
            return Err(Error::new(
                422,
                "invalid_request",
                "Expected exact loopback origins.",
            ));
        }
        Ok(())
    }
}
