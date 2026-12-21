//! Studio completion pages are bounded to one session and one historical
//! revision. Reading a catalog never starts a server or sends a model request.
use super::*;
use unicode_casefold::UnicodeCaseFold;

#[derive(PartialEq)]
struct View {
    owner: Option<String>,
    active: bool,
    revision: u64,
}

fn view(db: &Connection, req: &Call) -> Result<View> {
    let Some(sid) = req.query.get("session_id") else {
        return Ok(View {
            owner: None,
            active: false,
            revision: 0,
        });
    };
    crate::conversations::require_session(db, sid, false)?;
    Ok(db.query_row(
        "SELECT workspace_id,archived_at IS NULL,permission_revision FROM zeek_sessions WHERE id=?",
        [sid],
        |r| {
            Ok(View {
                owner: r.get(0)?,
                active: r.get(1)?,
                revision: r.get(2)?,
            })
        },
    )?)
}

fn resources(kind: &str, rows: Vec<Value>) -> Result<Vec<Value>> {
    rows.into_iter()
        .map(|row| {
            let (name, description) = if kind == "mcp" {
                (field(&row, "name")?, "MCP server")
            } else {
                (
                    field(&row["definition"], "name")?,
                    row["definition"]["description"].as_str().unwrap_or(""),
                )
            };
            Ok(json!({"id":row["id"],"name":name,"description":description,
            "qualified_name":row["source"]["qualified_name"],"available":row["enabled"],
            "source":row["source"],"diagnostics":row["diagnostics"]}))
        })
        .collect()
}

fn models(db: &Connection, owner: Option<&str>, cut: i64) -> Result<Vec<Value>> {
    let mut q = db.prepare_cached(
        "SELECT v.snapshot_json FROM zeek_providers p JOIN zeek_provider_versions v
        ON v.provider_id=p.id AND v.ordinal=(SELECT max(s.ordinal) FROM zeek_provider_versions s
            WHERE s.provider_id=p.id AND s.ordinal<=?1)
        WHERE v.deleted=0 AND (p.workspace_id IS NULL OR p.workspace_id=?2)",
    )?;
    let mut rows = q.query(rusqlite::params![cut, owner])?;
    let mut out = vec![];
    while let Some(row) = rows.next()? {
        let provider: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        let source = field(&provider, "id")?;
        let definition = &provider["definition"];
        let name = field(definition, "name")?;
        for profile in definition["model_profiles"]
            .as_array()
            .ok_or_else(conflict)?
        {
            let model = field(profile, "name")?;
            let id = format!("{source}/{model}");
            let mut description = profile["context_window_tokens"]
                .as_u64()
                .map(|n| format!("Context window: {n}; "))
                .unwrap_or_default();
            description.push_str(&format!(
                "Maximum output capability: {} tokens",
                profile["max_output_tokens"]
            ));
            out.push(
                json!({"id":id,"name":format!("{name}/{model}"),"description":description,
                "qualified_name":id,"available":provider["enabled"],"source":provider["source"],
                "diagnostics":provider["diagnostics"]}),
            );
        }
    }
    Ok(out)
}

fn fold(text: &str) -> String {
    text.case_fold().collect()
}

pub(super) async fn dispatch(store: &Store, req: Call) -> Result<Reply> {
    let kind = match req.parameter("kind") {
        Some("agents") => "agent",
        Some("skills") => "skill",
        Some("mcp") => "mcp",
        Some("models") => "models",
        Some("commands") => "commands",
        _ => return Err(invalid("Select a catalog.")),
    };
    let (session, req) = store.read(move |db| Ok((view(db, &req)?, req))).await?;
    if !req.query.contains_key("cursor") && !req.query.contains_key("snapshot_cursor") {
        match kind {
            "commands" => {}
            "models" => super::super::refresh(store, session.owner.as_deref()).await?,
            _ => refresh(store, session.owner.as_deref(), None, kind).await?,
        }
    }
    store.read(move|db|{
        if session!=view(db,&req)?{return Err(conflict())}
        let workspace=session.owner.as_deref();
        let filter=req.query.get("query").map(|s|fold(s)).unwrap_or_default();
        let scope=digest(&json!(["completion",kind,req.query.get("session_id"),workspace,
            session.active,session.revision,filter]))?;
        let current=match kind{
            "commands"=>0,
            "models"=>db.query_row("SELECT ifnull(max(ordinal),0) FROM zeek_provider_versions",[],|r|r.get(0))?,
            _=>catalog::current(db)?,
        };
        catalog::window(db,&req,&scope,current,|cut|{
            let mut items=match kind{
                "models"=>models(db,workspace,cut)?,
                "commands"=>crate::workflows::commands_catalog(session.active).into_iter()
                    .map(|command|json!({"id":format!("command:{}",command["name"].as_str().unwrap_or("")),
                        "name":command["name"],"description":command["description"],"available":command["available"]}))
                    .collect(),
                _=>resources(kind,catalog::snapshot(db,kind,workspace,current,cut)?)?,
            };
            if !filter.is_empty(){
                items.retain(|row|fold(&["name","qualified_name","description"]
                    .map(|k|row[k].as_str().unwrap_or("")).join(" ")).contains(&filter));
            }
            items.sort_by_cached_key(|v|(fold(v["name"].as_str().unwrap_or("")),v["id"].as_str().unwrap_or("").to_owned()));
            Ok(items)
        })
    }).await
}
