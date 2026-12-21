//! A closed draft-2020-12 subset. Resolve references locally before building
//! a validator and bound both expansion depth and aggregate visits.
use super::*;
use std::{cmp::Ordering, collections::BTreeSet};

const ANNOTATIONS: &[&str] = &["title", "description", "default", "examples", "$schema"];
const RULES: &[&str] = &[
    "$ref",
    "$defs",
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "minItems",
    "maxItems",
    "uniqueItems",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "enum",
    "const",
];

pub(super) fn pointer(value: &str) -> Result<Vec<String>> {
    let path = value.strip_prefix('/').ok_or(Error::Binding)?;
    path.split('/')
        .map(|item| {
            let mut result = String::new();
            let mut chars = item.chars();
            while let Some(c) = chars.next() {
                if c == '~' {
                    result.push(match chars.next() {
                        Some('0') => '~',
                        Some('1') => '/',
                        _ => return Err(Error::Binding),
                    })
                } else {
                    result.push(c)
                }
            }
            Ok(result)
        })
        .collect()
}

fn unquote(raw: &str) -> Result<String> {
    let mut bytes = raw.as_bytes();
    let mut value = Vec::with_capacity(raw.len());
    while let Some((&first, tail)) = bytes.split_first() {
        bytes = tail;
        if first != b'%' {
            value.push(first);
            continue;
        }
        let hex =
            std::str::from_utf8(bytes.get(..2).ok_or(Error::Schema)?).map_err(|_| Error::Schema)?;
        value.push(u8::from_str_radix(hex, 16).map_err(|_| Error::Schema)?);
        bytes = &bytes[2..];
    }
    String::from_utf8(value).map_err(|_| Error::Schema)
}

pub(crate) struct Profile<'a> {
    pub defs: &'a Object,
    pub remaining: usize,
}

impl Profile<'_> {
    pub(crate) fn resolve(&mut self, input: &Value) -> Result<Value> {
        let mut root = input.clone();
        if !root.is_object() {
            return Err(Error::Schema);
        }
        let mut defs = self.defs.clone();
        if let Some(local) = root.get("$defs") {
            defs.extend(object(local)?.clone());
        }
        root["$defs"] = Value::Object(defs);
        let result = self.walk(&root, &root, &mut BTreeSet::new(), 0)?;
        validator(&result)?;
        Ok(result)
    }

    fn walk(
        &mut self,
        node: &Value,
        root: &Value,
        active: &mut BTreeSet<usize>,
        depth: usize,
    ) -> Result<Value> {
        if depth > MAX_DEPTH || self.remaining == 0 {
            return Err(Error::Limit);
        }
        self.remaining -= 1;
        if node.is_boolean() {
            return Ok(node.clone());
        }
        let locator = std::ptr::from_ref(node) as usize;
        if !active.insert(locator) {
            return Err(Error::Schema);
        }
        let properties = node.as_object().ok_or(Error::Schema)?;
        if properties
            .keys()
            .any(|s| !RULES.contains(&s.as_str()) && !ANNOTATIONS.contains(&s.as_str()))
            || node.get("$schema").is_some_and(|s| {
                s != "https://json-schema.org/draft/2020-12/schema"
                    && s != "https://json-schema.org/draft/2020-12/schema#"
            })
        {
            return Err(Error::Schema);
        }
        if let Some(defs) = node.get("$defs") {
            for child in object(defs)?.values() {
                self.walk(child, root, active, depth + 1)?;
            }
        }
        let mut result = Object::new();
        if let Some(reference) = node.get("$ref") {
            if properties.keys().any(|s| {
                !matches!(s.as_str(), "$defs" | "$ref") && !ANNOTATIONS.contains(&s.as_str())
            }) {
                return Err(Error::Schema);
            }
            let encoded = reference
                .as_str()
                .and_then(|s| s.strip_prefix('#'))
                .ok_or(Error::Schema)?;
            let mut target = root;
            for key in pointer(&unquote(encoded)?)? {
                target = target.get(key).ok_or(Error::Schema)?;
            }
            let expanded = self.walk(target, root, active, depth + 1)?;
            result = object(&expanded)?.clone();
        }
        for (k, v) in properties {
            let resolved = match k.as_str() {
                "$defs" | "$ref" => continue,
                "properties" => {
                    let mut fields = Object::new();
                    for (name, child) in object(v)? {
                        fields.insert(name.clone(), self.walk(child, root, active, depth + 1)?);
                    }
                    Value::Object(fields)
                }
                "items" | "additionalProperties" => self.walk(v, root, active, depth + 1)?,
                _ => v.clone(),
            };
            result.insert(k.clone(), resolved);
        }
        active.remove(&locator);
        Ok(Value::Object(result))
    }
}

pub(super) fn validator(schema: &Value) -> Result<jsonschema::Validator> {
    jsonschema::options()
        .with_draft(jsonschema::Draft::Draft202012)
        .build(schema)
        .map_err(|_| Error::Schema)
}

pub(crate) fn validate(schema: &Value, value: &Value) -> Result<()> {
    if !validator(schema)?.is_valid(value) {
        return Err(Error::Value);
    }
    Ok(())
}

pub(super) const OBJECT: u8 = 1;
pub(super) const ARRAY: u8 = 2;
pub(super) const STRING: u8 = 4;
pub(super) const BOOLEAN: u8 = 8;
pub(super) const NULL: u8 = 16;
pub(super) const INTEGER: u8 = 32;
pub(super) const NUMBER: u8 = 64 | INTEGER;
pub(super) fn kind(name: &str) -> u8 {
    match name {
        "object" => OBJECT,
        "array" => ARRAY,
        "string" => STRING,
        "boolean" => BOOLEAN,
        "null" => NULL,
        "integer" => INTEGER,
        "number" => NUMBER,
        _ => 0,
    }
}
pub(super) fn kinds(schema: &Value) -> u8 {
    match schema.get("type") {
        Some(Value::String(name)) => kind(name),
        Some(Value::Array(names)) => names
            .iter()
            .filter_map(|v| v.as_str())
            .fold(0, |t, s| t | kind(s)),
        _ => 127,
    }
}

pub(super) fn select<'a>(source: &'a Value, parts: &[String]) -> Result<&'a Value> {
    let mut schema = source;
    for part in parts {
        schema = match kinds(schema) {
            OBJECT => schema["properties"]
                .get(part)
                .or_else(|| schema.get("additionalProperties").filter(|v| v.is_object()))
                .ok_or(Error::Binding)?,
            ARRAY => {
                let ix = part.parse::<u64>().map_err(|_| Error::Binding)?;
                if part != &ix.to_string() || ix >= schema["maxItems"].as_u64().unwrap_or(u64::MAX)
                {
                    return Err(Error::Binding);
                }
                schema.get("items").unwrap_or(&Value::Bool(true))
            }
            _ => return Err(Error::Binding),
        }
    }
    Ok(schema)
}

pub(super) fn numeric(left: &Value, right: &Value) -> Result<Ordering> {
    let integer = |v: &Value| {
        v.as_i64()
            .map(i128::from)
            .or_else(|| v.as_u64().map(i128::from))
    };
    let l = integer(left);
    let r = integer(right);
    let a = left.as_f64().ok_or(Error::Value)?;
    let b = right.as_f64().ok_or(Error::Value)?;
    let compare = |x: i128, y: f64| {
        let truncated = y as i128;
        x.cmp(&truncated)
            .then_with(|| 0f64.partial_cmp(&y.fract()).unwrap_or(Ordering::Equal))
    };
    Ok(match (l, r) {
        (Some(x), Some(y)) => x.cmp(&y),
        (Some(x), None) => compare(x, b),
        (None, Some(y)) => compare(y, a).reverse(),
        (None, None) => a.partial_cmp(&b).ok_or(Error::Value)?,
    })
}

fn within(source: &Value, target: &Value) -> bool {
    for (closed, open, lower) in [
        ("minimum", "exclusiveMinimum", true),
        ("maximum", "exclusiveMaximum", false),
    ] {
        for goal in [closed, open] {
            let Some(y) = target.get(goal) else { continue };
            let meets = [closed, open].into_iter().any(|key| {
                let Some(x) = source.get(key) else {
                    return false;
                };
                let Ok(order) = numeric(x, y) else {
                    return false;
                };
                if order == Ordering::Equal {
                    goal == closed || key == open
                } else {
                    order.is_gt() == lower
                }
            });
            if !meets {
                return false;
            }
        }
    }
    true
}

fn bounded(source: &Value, target: &Value, lo: &str, hi: &str) -> bool {
    source[lo].as_u64().unwrap_or(0) >= target[lo].as_u64().unwrap_or(0)
        && source[hi].as_u64().unwrap_or(u64::MAX) <= target[hi].as_u64().unwrap_or(u64::MAX)
}

/// Conservative inclusion proof. It is insufficient to validate a single
/// example because every value an upstream node can emit must be accepted.
pub fn accepts(source: &Value, target: &Value) -> bool {
    if source == false || target == true || target.as_object().is_some_and(|v| v.is_empty()) {
        return true;
    }
    if target == false {
        return false;
    }
    if source.get("const").is_some() || source.get("enum").is_some() {
        let Ok(origin) = validator(source) else {
            return false;
        };
        let Ok(destination) = validator(target) else {
            return false;
        };
        return source
            .get("const")
            .into_iter()
            .chain(source["enum"].as_array().into_iter().flatten())
            .all(|v| !origin.is_valid(v) || destination.is_valid(v));
    }
    let possible = kinds(source);
    if target.get("const").is_some()
        || target.get("enum").is_some()
        || possible & !kinds(target) != 0
    {
        return false;
    }
    if possible & STRING != 0 && !bounded(source, target, "minLength", "maxLength") {
        return false;
    }
    if possible & NUMBER != 0 && !within(source, target) {
        return false;
    }
    if possible & ARRAY != 0 {
        let max = source["maxItems"].as_u64().unwrap_or(u64::MAX);
        if !bounded(source, target, "minItems", "maxItems")
            || target["uniqueItems"] == true && source["uniqueItems"] != true && max > 1
            || max > 0
                && !accepts(
                    source.get("items").unwrap_or(&Value::Bool(true)),
                    target.get("items").unwrap_or(&Value::Bool(true)),
                )
        {
            return false;
        }
    }
    if possible & OBJECT != 0 {
        if target["required"]
            .as_array()
            .into_iter()
            .flatten()
            .any(|key| {
                !source["required"]
                    .as_array()
                    .is_some_and(|keys| keys.contains(key))
            })
        {
            return false;
        }
        let a = source
            .get("additionalProperties")
            .unwrap_or(&Value::Bool(true));
        let b = target
            .get("additionalProperties")
            .unwrap_or(&Value::Bool(true));
        for name in [&source["properties"], &target["properties"]]
            .into_iter()
            .filter_map(Value::as_object)
            .flat_map(|fields| fields.keys())
        {
            if !accepts(
                source["properties"].get(name).unwrap_or(a),
                target["properties"].get(name).unwrap_or(b),
            ) {
                return false;
            }
        }
        if !accepts(a, b) {
            return false;
        }
    }
    true
}
