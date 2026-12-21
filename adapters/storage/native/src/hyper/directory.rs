use super::*;

pub(super) fn registered(db: &Connection) -> Result<Vec<Workspace>> {
    let mut query=db.prepare_cached(
        "SELECT id,display_name,canonical_root,aliases,description,version,location_epoch,purpose_revision
         FROM zeek_workspaces WHERE deleted_at IS NULL AND archived_at IS NULL ORDER BY display_name_key,id")?;
    let mut rows = query.query([])?;
    let mut workspaces = vec![];
    while let Some(r) = rows.next()? {
        workspaces.push(Workspace {
            id: r.get(0)?,
            name: r.get(1)?,
            root_path: r.get(2)?,
            aliases: serde_json::from_str(&r.get::<_, String>(3)?)?,
            description: r.get(4)?,
            version: r.get(5)?,
            location_epoch: r.get(6)?,
            binding_revision: r.get(7)?,
        });
    }
    Ok(workspaces)
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let mut data = vec![];
    if req.operation == "listHyperWorkspaces" {
        let term = zeekagent_coordination::directory::normalized(query(req, "query").unwrap_or(""));
        for item in registered(db)? {
            if term.is_empty()
                || [&item.id, &item.name, &item.root_path, &item.description]
                    .into_iter()
                    .chain(&item.aliases)
                    .any(|key| zeekagent_coordination::directory::normalized(key).contains(&term))
            {
                data.push(serde_json::to_value(item)?);
            }
        }
    } else {
        let id = query(req, "workspace_id");
        let mut items=db.prepare_cached(
            "SELECT s.id,w.id,w.display_name,s.title,s.updated_at,r.id,r.status
             FROM zeek_sessions s JOIN zeek_workspaces w ON w.id=s.workspace_id
             LEFT JOIN zeek_runs r ON r.id=coalesce(s.active_run_id,
                (SELECT id FROM zeek_runs WHERE session_id=s.id ORDER BY created_at DESC,id DESC LIMIT 1))
             WHERE (?1 IS NULL OR w.id=?1) AND w.archived_at IS NULL AND w.deleted_at IS NULL
             AND s.archived_at IS NULL AND s.deleted_at IS NULL ORDER BY s.updated_at DESC,s.id")?;
        let mut it = items.query([id])?;
        while let Some(r) = it.next()? {
            data.push(
                json!({"session_id":r.get::<_,String>(0)?,"workspace_id":r.get::<_,String>(1)?,
                "workspace_name":r.get::<_,String>(2)?,"session_title":r.get::<_,String>(3)?,
                "updated_at":r.get::<_,String>(4)?,"run_id":r.get::<_,Option<String>>(5)?,
                "run_status":r.get::<_,Option<String>>(6)?}),
            );
        }
    }
    Ok(ok(page(db, req, data)?))
}
