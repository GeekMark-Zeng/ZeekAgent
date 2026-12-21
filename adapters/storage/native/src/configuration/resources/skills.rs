use super::*;

const BUILTINS: [(&str, &[u8]); 5] = [
    (
        "zeek-verification",
        include_bytes!("../../../../../../resources/skills/zeek-verification/SKILL.md"),
    ),
    (
        "zeek-debugging",
        include_bytes!("../../../../../../resources/skills/zeek-debugging/SKILL.md"),
    ),
    (
        "zeek-data-migrations",
        include_bytes!("../../../../../../resources/skills/zeek-data-migrations/SKILL.md"),
    ),
    (
        "zeek-code-review",
        include_bytes!("../../../../../../resources/skills/zeek-code-review/SKILL.md"),
    ),
    (
        "zeek-api-changes",
        include_bytes!("../../../../../../resources/skills/zeek-api-changes/SKILL.md"),
    ),
];

fn bad() -> Error {
    invalid("Invalid skill definition or directory name.")
}

fn selectors(input: &str) -> Result<Vec<String>> {
    let mut result = vec![];
    let mut quoted = None;
    let mut word = String::new();
    let mut started = false;
    for c in input.chars() {
        if let Some(delimiter) = quoted {
            if c == delimiter {
                quoted = None
            } else {
                word.push(c)
            }
        } else if c == '\'' || c == '"' {
            started = true;
            quoted = Some(c);
        } else if c.is_ascii_whitespace() {
            if started {
                result.push(std::mem::take(&mut word));
            }
            started = false;
        } else {
            started = true;
            word.push(c);
        }
    }
    if started {
        result.push(word)
    }
    if quoted.is_some() {
        return Err(bad());
    }
    Ok(result)
}

pub(super) fn normalized(mut definition: Value) -> Result<Value> {
    validation::check("SkillDefinition", &definition)?;
    let map = definition.as_object_mut().ok_or_else(bad)?;
    map.entry("metadata").or_insert(json!({}));
    map.entry("allowed_tools").or_insert(json!([]));
    if !definition["description"]
        .as_str()
        .is_some_and(|v| !v.trim().is_empty())
        || definition["allowed_tools"]
            .as_array()
            .ok_or_else(bad)?
            .iter()
            .any(|v| {
                !v.as_str()
                    .is_some_and(|s| !s.trim().is_empty() && !s.contains(['\n', '\r', '\0']))
            })
    {
        return Err(bad());
    }
    Ok(definition)
}

pub(super) fn parse(bytes: &[u8], name: &str) -> Result<Value> {
    let declaration = package_definition(bytes)?;
    if declaration["name"] != name {
        return Err(bad());
    }
    Ok(declaration)
}

pub(super) fn package_definition(bytes: &[u8]) -> Result<Value> {
    let data = std::str::from_utf8(bytes).map_err(|_| bad())?;
    let mut lines = data.trim_start_matches('\u{feff}').split_inclusive('\n');
    if lines.next().is_none_or(|v| v.trim() != "---") {
        return Err(bad());
    }
    let mut front = String::new();
    loop {
        let line = lines.next().ok_or_else(bad)?;
        if line.trim() == "---" {
            break;
        }
        front.push_str(line);
    }
    let mut declaration = yaml::parse(front.as_bytes())?;
    let map = declaration.as_object_mut().ok_or_else(bad)?;
    if map.contains_key("allowed_tools") || map.contains_key("body") {
        return Err(bad());
    }
    if let Some(raw) = map.remove("allowed-tools") {
        map.insert(
            "allowed_tools".into(),
            json!(selectors(raw.as_str().ok_or_else(bad)?)?),
        );
    }
    map.insert("body".into(), Value::String(lines.collect()));
    normalized(declaration)
}

pub(super) fn warnings(value: &Value) -> Value {
    if value["allowed_tools"]
        .as_array()
        .is_some_and(|t| !t.is_empty())
    {
        json!([diagnostic(
            "skill_tools_are_not_grants",
            "info",
            "Declared skill tools do not expand agent or service permissions.",
            json!({})
        )])
    } else {
        json!([])
    }
}

pub(super) fn validate(req: &Call) -> Result<Reply> {
    validation::check("SkillValidation", &req.body)?;
    let definition = normalized(req.body["definition"].clone())?;
    let valid = req
        .body
        .get("directory_name")
        .is_none_or(|v| *v == definition["name"]);
    let diagnostics = if valid {
        warnings(&definition)
    } else {
        json!([diagnostic(
            "skill_directory_mismatch",
            "error",
            "The skill name must match its directory.",
            json!({})
        )])
    };
    Ok(Reply::json(
        200,
        json!({"valid":valid,"diagnostics":diagnostics}),
    ))
}

pub(super) fn encode(definition: &Value) -> Result<Vec<u8>> {
    let mut data = definition.clone();
    let fields = data.as_object_mut().ok_or_else(bad)?;
    let body = fields.remove("body").ok_or_else(bad)?;
    let allowed = fields.remove("allowed_tools").ok_or_else(bad)?;
    let args = allowed.as_array().ok_or_else(bad)?;
    if !args.is_empty() {
        let source = args
            .iter()
            .map(|v| {
                let s = v.as_str().ok_or_else(bad)?;
                if s.chars()
                    .all(|c| c.is_ascii_alphanumeric() || "_-:.*/".contains(c))
                {
                    Ok(s.to_owned())
                } else {
                    Ok(format!("'{}'", s.replace('\'', "'\"'\"'")))
                }
            })
            .collect::<Result<Vec<_>>>()?
            .join(" ");
        data["allowed-tools"] = json!(source);
    }
    let front = String::from_utf8(yaml::encode(&data)?).map_err(|_| bad())?;
    let front = front.strip_prefix("---\n").unwrap_or(&front);
    let output = format!("---\n{front}---\n{}", body.as_str().ok_or_else(bad)?).into_bytes();
    if parse(&output, field(definition, "name")?)? != *definition {
        return Err(bad());
    }
    Ok(output)
}

fn identity(source: &Source<'_>, name: &str) -> Result<String> {
    let root = if let Some(scope) = source.scope {
        let prefix = if source.layer.ends_with("_common") {
            ".agents/skills".to_owned()
        } else {
            scope.file("skills")
        };
        public_path(&scope.root.join(prefix))?
    } else {
        "builtin".to_owned()
    };
    let hash = digest(
        &json!({"scope":source.layer,"root":root,"workspace_id":source.owner(),
        "plugin":null,"directory":name}),
    )?;
    Ok(format!("skill_{}", &hash[7..39]))
}

pub(super) fn build(source: Source<'_>, definition: Value, assets: Vec<String>) -> Result<Entry> {
    let id = identity(&source, field(&definition, "name")?)?;
    let diagnostics = warnings(&definition);
    let mut entry = source.entry("skill", &id, definition)?;
    entry.value["resource_paths"] = json!(assets);
    entry.value["overridden_sources"] = json!([]);
    entry.value["diagnostics"] = diagnostics;
    Ok(entry)
}

pub(super) fn builtin(target: &mut Entries) -> Result<()> {
    for (name, bytes) in BUILTINS {
        let source = Source {
            scope: None,
            layer: "builtin",
            path: None,
            digest: files::hash(Some(bytes)),
        };
        let entry = build(source, parse(bytes, name)?, vec![])?;
        target.insert(entry.id().to_owned(), entry);
    }
    Ok(())
}

pub(super) fn scan(
    scope: &Scope,
    layer: &str,
    target: &mut Entries,
    budget: &mut usize,
) -> Result<()> {
    let prefix = if layer.ends_with("_common") {
        ".agents/skills".to_owned()
    } else {
        scope.file("skills")
    };
    let mut count = 10000_usize;
    for dir in scope.list(&prefix)? {
        count = count.checked_sub(1).ok_or_else(too_large)?;
        let directory = format!("{prefix}/{dir}");
        if dir.starts_with('.') || !scope.directory(&directory)? {
            continue;
        }
        let relative = format!("{directory}/SKILL.md");
        let raw = scope.read(&relative);
        if matches!(raw, Ok(None)) {
            continue;
        }
        let source = Source {
            scope: Some(scope),
            layer,
            path: Some(relative),
            digest: files::hash(raw.as_ref().ok().and_then(|v| v.as_deref())),
        };
        let data = match raw {
            Ok(Some(bytes)) => {
                *budget = budget.checked_sub(bytes.len()).ok_or_else(too_large)?;
                parse(&bytes, &dir)
                    .and_then(|value| Ok((value, scope.assets(&directory, &mut count)?)))
            }
            _ => Err(bad()),
        };
        let entry = match data {
            Ok((value, paths)) => build(source, value, paths)?,
            Err(e) if e.status == 413 => return Err(e),
            Err(_) => {
                // Reserve the broken name in this layer. An invalid override never
                // silently enables an unrelated lower-priority source.
                let id = identity(&source, &dir)?;
                let mut unavailable = source.entry("skill", &id, json!({"name":dir}))?;
                unavailable.blocked = true;
                unavailable.value["diagnostics"] = json!([diagnostic(
                    "invalid_skill_source",
                    "error",
                    "This skill source is invalid and cannot be selected.",
                    json!({})
                )]);
                unavailable
            }
        };
        if target.insert(entry.id().to_owned(), entry).is_some() {
            return Err(conflict());
        }
    }
    Ok(())
}
