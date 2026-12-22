//! Project only admitted task references. A bare mention is meaningful only when
//! it resolves to an allowed template. Files and quoted examples grant nothing.
use super::*;

fn visible(text: &str, output: &mut Vec<String>) {
    let mut fence = None;
    for line in text.lines() {
        let trimmed = line.trim_start_matches(' ');
        let indent = line.len() - trimmed.len();
        if indent >= 4 || trimmed.starts_with(['>', '\t']) {
            continue;
        }
        if let Some(c @ ('`' | '~')) = trimmed.chars().next() {
            let size = trimmed.chars().take_while(|v| *v == c).count();
            if size >= 3 {
                if fence.is_none() {
                    fence = Some((c, size))
                } else if fence.is_some_and(|(ch, len)| c == ch && size >= len) {
                    fence = None
                }
                continue;
            }
        }
        if fence.is_some() {
            continue;
        }
        let mut rest = trimmed;
        let mut previous = None;
        while let Some(ch) = rest.chars().next() {
            if ["http://", "https://", "mailto:"]
                .iter()
                .any(|prefix| rest.starts_with(prefix))
            {
                rest = rest.split_once(char::is_whitespace).map_or("", |v| v.1);
                previous = None;
                continue;
            }
            if matches!(ch, '`' | '\'' | '"' | '\u{2018}' | '\u{201c}') {
                let close = match ch {
                    '\u{2018}' => '\u{2019}',
                    '\u{201c}' => '\u{201d}',
                    other => other,
                };
                let count = if ch == '`' {
                    rest.chars().take_while(|c| *c == ch).count()
                } else {
                    1
                };
                let closing = close.to_string().repeat(count);
                let after = &rest[count * ch.len_utf8()..];
                if let Some((_, tail)) = after.split_once(&closing) {
                    rest = tail;
                    previous = None;
                    continue;
                }
            }
            rest = &rest[ch.len_utf8()..];
            if ch == '@'
                && !previous
                    .is_some_and(|c: char| c.is_ascii_alphanumeric() || "._%+@\\-".contains(c))
            {
                let end = rest
                    .find(|c: char| !c.is_alphanumeric() && !"_:.-".contains(c))
                    .unwrap_or(rest.len());
                if end > 0 && !rest[end..].starts_with('@') {
                    let name = rest[..end].trim_end_matches('.');
                    if !name.is_empty() {
                        output.push(name.to_owned())
                    }
                }
            }
            previous = Some(ch);
        }
    }
}

fn requested(data: &Value, agent: &Value) -> Result<Vec<String>> {
    let policy = &agent["definition"]["delegation"];
    let allowed = policy["template_refs"].as_array().ok_or_else(conflict)?;
    let mut refs = Vec::new();
    for raw in data["mentioned_agents"].as_array().into_iter().flatten() {
        refs.push((raw.as_str().ok_or_else(conflict)?.to_owned(), true));
    }
    if !allowed.is_empty() {
        let mut scanned = vec![];
        for block in data["content_blocks"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|b| b["type"] == "text")
        {
            visible(block["text"].as_str().ok_or_else(conflict)?, &mut scanned);
        }
        refs.extend(scanned.into_iter().map(|name| (name, false)));
    }
    let mut selected = vec![];
    for (name, explicit) in refs {
        let mut hits = allowed
            .iter()
            .filter_map(Value::as_str)
            .filter(|v| *v == name || v.rsplit(':').next() == Some(name.as_str()));
        let Some(target) = hits.next() else {
            if explicit {
                return Err(forbidden());
            }
            continue;
        };
        if hits.next().is_some() || policy["enabled"] != true {
            return Err(forbidden());
        }
        if !selected.iter().any(|s| s == target) {
            selected.push(target.to_owned());
        }
    }
    Ok(selected)
}

fn selection(item: &Value) -> Value {
    json!({"id":item["id"],"version":item["version"],"name":item["definition"]["name"],
        "digest":item["source"]["digest"],"qualified_name":item["source"]["qualified_name"]})
}

fn permitted(agent: &Value, item: &Value) -> bool {
    agent["definition"]["skills"]
        .as_array()
        .is_some_and(|refs| {
            refs.iter().any(|v| {
                v == "*"
                    || v == &item["id"]
                    || v == &item["definition"]["name"]
                    || v == &item["source"]["qualified_name"]
            })
        })
}

pub(crate) struct Attachments {
    pub selected: Vec<Value>,
    pub available: Vec<Value>,
    pub templates: Vec<Value>,
}

pub(crate) fn attach(
    db: &Connection,
    owner: Option<&str>,
    agent: &Value,
    input: &Value,
) -> Result<Attachments> {
    let mut selected = vec![];
    let available = catalog::effective(catalog::load(db, "skill", owner)?.values());
    if let Some(ids) = input["selected_skill_ids"]
        .as_array()
        .filter(|items| !items.is_empty())
    {
        for id in ids {
            let item = available
                .iter()
                .find(|item| &item["id"] == id)
                .ok_or_else(|| Error::missing().details(json!({"skill_id":id})))?;
            if item["enabled"] != true || !permitted(agent, item) {
                return Err(forbidden());
            }
            selected.push(selection(item));
        }
    }
    let mut tasks = vec![];
    for reference in requested(input, agent)? {
        let mut binding = bind_template(db, owner, &reference)?;
        binding["reference"] = json!(reference);
        tasks.push(binding);
    }
    let available = available
        .iter()
        .filter(|row| row["enabled"] == true && permitted(agent, row))
        .map(selection)
        .collect();
    Ok(Attachments {
        selected,
        available,
        templates: tasks,
    })
}

pub fn use_skill(
    db: &Connection,
    lease: &zeekagent_kernel::Lease,
    reference: &str,
) -> Result<Value> {
    let frozen = &lease.configuration;
    if !allowed_tools(db, frozen)?.contains("use_skill")
        || frozen["workspace_id"] != json!(lease.workspace_id)
    {
        return Err(forbidden());
    }
    let allowed = frozen["available_skills"]
        .as_array()
        .ok_or_else(forbidden)?;
    let mut options = skills(db, lease.workspace_id.as_deref())?
        .into_iter()
        .filter(|item| {
            (item["id"] == reference
                || item["definition"]["name"] == reference
                || item["source"]["qualified_name"] == reference)
                && allowed.contains(&selection(item))
                && permitted(&frozen["agent_binding"], item)
        });
    let row = options.next().ok_or_else(Error::missing)?;
    if options.next().is_some() {
        return Err(conflict());
    }
    let id = field(&row, "id")?;
    Ok(
        json!({"zeek_skill_activation":{"id":id,"version":row["version"],"digest":row["source"]["digest"]},
        "name":row["definition"]["name"],"content":row["definition"]["body"],"base_uri":format!("skill://{id}/"),
        "resources":row["resource_paths"]}),
    )
}

/// Selected skill text is read from the admitted revision. Resource paths are
/// references only; no auxiliary content or execution permission is implied.
pub fn selected_skills(db: &Connection, frozen: &Value) -> Result<Vec<Value>> {
    let Some(selected) = frozen["selected_skills"]
        .as_array()
        .filter(|list| !list.is_empty())
    else {
        return Ok(vec![]);
    };
    let owner = frozen["workspace_id"].as_str();
    let active = bind_agent(db, owner, "zeekagent")?;
    if active != frozen["agent_binding"] {
        return Err(conflict());
    }
    let available = skills(db, owner)?;
    selected
        .iter()
        .map(|binding| {
            let resource = available
                .iter()
                .find(|row| row["id"] == binding["id"])
                .ok_or_else(Error::missing)?;
            if selection(resource) != *binding || !permitted(&active, resource) {
                return Err(forbidden());
            }
            Ok(resource.clone())
        })
        .collect()
}

/// Re-authorization compares immutable identities, including any inherited main
/// definition. A newer source cannot silently supply different tools or prompts.
pub fn verify_selection(db: &Connection, frozen: &Value) -> Result<()> {
    let owner = frozen["workspace_id"].as_str();
    let current = bind_agent(db, owner, "zeekagent")?;
    if current != frozen["agent_binding"] {
        return Err(conflict());
    }
    crate::verification::configured::templates::verify(db, frozen)?;
    if let Some(candidates) = frozen["template_bindings"].as_array() {
        for expected in candidates {
            let reference = field(expected, "reference")?;
            let mut actual = bind_template(db, owner, reference)?;
            actual["reference"] = json!(reference);
            if *expected != actual {
                return Err(conflict());
            }
        }
    }
    if frozen["selected_skills"]
        .as_array()
        .is_some_and(|v| !v.is_empty())
    {
        selected_skills(db, frozen)?;
    }
    Ok(())
}

pub fn allowed_tools(db: &Connection, frozen: &Value) -> Result<BTreeSet<String>> {
    verify_selection(db, frozen)?;
    let declared = frozen["agent_binding"]["definition"]["tools"]
        .as_array()
        .ok_or_else(conflict)?;
    let selected = frozen["agent_binding"]["effective_tools"]
        .as_array()
        .ok_or_else(conflict)?;
    let retained = frozen
        .get("historical_boundary")
        .map(|v| v["allowed_tools"].as_array().ok_or_else(conflict))
        .transpose()?;
    Ok(selected
        .iter()
        .filter(|name| declared.contains(name))
        .filter(|name| retained.is_none_or(|allowed| allowed.contains(name)))
        .filter_map(|s| s.as_str().map(str::to_owned))
        .collect())
}
