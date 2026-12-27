//! Project the same authenticated, immutable counts in each run view. No
//! workspace reads, run revisions or filesystem work inside SQLite snapshots.
use super::*;
use std::collections::BTreeMap;

type Confirmed = BTreeMap<String, Value>;

fn confirmed(db: &Connection, run: &str) -> Result<Confirmed> {
    let data = change_record::recorded_changes(db, run)?;
    if data["unknown_operations"] != 0 || data["active_operations"] != 0 {
        return Ok(Confirmed::new());
    }
    Ok(data["files"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|entry| entry["continuous"] == true)
        .filter_map(|file| Some((file["path"].as_str()?.to_owned(), file.clone())))
        .collect())
}

// A few old delivery snapshots reported a discontinuity even though the
// settled action history ties both endpoints to exactly the same file.
pub(super) fn reconcile(
    db: &Connection,
    run: &str,
    file: &mut Value,
    cache: &mut Option<Confirmed>,
) -> Result<()> {
    if file["line_stats_unavailable"] != "intervening_changes" {
        return Ok(());
    }
    if cache.is_none() {
        *cache = Some(confirmed(db, run)?);
    }
    let Some(path) = file["path"].as_str() else {
        return Ok(());
    };
    let Some(saved) = cache.as_ref().and_then(|entries| entries.get(path)) else {
        return Ok(());
    };
    if ["kind", "before_hash", "after_hash"]
        .iter()
        .any(|k| file[*k] != saved[*k])
    {
        return Ok(());
    }
    for (key, value) in saved.as_object().ok_or_else(Error::unavailable)? {
        file[key] = value.clone();
    }
    let fields = file.as_object_mut().ok_or_else(Error::unavailable)?;
    for key in ["added_lines", "deleted_lines", "line_stats_unavailable"] {
        fields.remove(key);
    }
    Ok(())
}

struct Projection {
    run: usize,
    phase: usize,
    file: usize,
    input: StatInput,
}

#[derive(Default)]
struct Plan {
    checks: Vec<Access>,
    files: Vec<Projection>,
}

fn runs<'a>(body: &'a mut Value, operation: &str) -> &'a mut [Value] {
    match operation {
        "getRun" => std::slice::from_mut(body),
        "getRunSnapshot" => body.get_mut("run").map_or(&mut [], std::slice::from_mut),
        "listSessionRuns" | "listTurnRuns" => body
            .get_mut("items")
            .and_then(Value::as_array_mut)
            .map_or(&mut [], Vec::as_mut_slice),
        _ => &mut [],
    }
}

impl Plan {
    fn prepare(&mut self, db: &Connection, index: usize, run: &mut Value) -> Result<()> {
        let Some(id) = run["id"].as_str() else {
            return Ok(());
        };
        let mut access = Access {
            run: id.to_owned(),
            session: field(run, "session_id")?.into(),
            objects: vec![],
        };
        let Some(phases) = run.get_mut("phases").and_then(Value::as_array_mut) else {
            return Ok(());
        };
        let mut cache = None;
        let start = self.files.len();
        for (phase, entry) in phases.iter_mut().enumerate() {
            if entry["phase"] != "response" || entry["status"] != "completed" {
                continue;
            }
            let Some(files) = entry
                .pointer_mut("/details/delivery/files")
                .and_then(Value::as_array_mut)
            else {
                continue;
            };
            for (file, item) in files.iter_mut().enumerate().filter(|(_, v)| v.is_object()) {
                reconcile(db, &access.run, item, &mut cache)?;
                if item["added_lines"].is_u64() && item["deleted_lines"].is_u64()
                    || !matches!(
                        item["line_stats_unavailable"].as_str(),
                        None | Some("binary_or_non_utf8")
                    )
                {
                    continue;
                }
                self.files.push(Projection {
                    run: index,
                    phase,
                    file,
                    input: access.stats(db, item),
                });
            }
        }
        if self.files.len() != start {
            self.checks.push(access);
        }
        Ok(())
    }
}

pub async fn read_with_delivery(
    store: &Store,
    request: Call,
    read: impl FnOnce(&Connection, &mut Call) -> Result<Reply> + Send + 'static,
) -> Result<Reply> {
    inspect_with_delivery(&store.view, request, read).await
}

pub(crate) async fn inspect_with_delivery(
    store: &ReadView,
    mut request: Call,
    read: impl FnOnce(&Connection, &mut Call) -> Result<Reply> + Send + 'static,
) -> Result<Reply> {
    let (mut reply, request, plan) = store
        .read(move |db| {
            let mut reply = read(db, &mut request)?;
            let mut plan = Plan::default();
            for (index, run) in runs(&mut reply.body, &request.operation)
                .iter_mut()
                .enumerate()
            {
                plan.prepare(db, index, run)?;
            }
            Ok((reply, request, plan))
        })
        .await?;
    if plan.files.is_empty() {
        return Ok(reply);
    }
    let root = store.directory().to_owned();
    let mut body = reply.body.take();
    reply.body = comparison::project(store, Arc::new(request), move |docs, req| {
        let rows = runs(&mut body, &req.operation);
        for p in plan.files {
            let file = &mut rows[p.run]["phases"][p.phase]["details"]["delivery"]["files"][p.file];
            add_stats(file, p.input, docs, &root);
        }
        Ok(body)
    })
    .await?;
    store
        .read(move |db| {
            for access in plan.checks {
                access.check(db)?;
            }
            Ok(())
        })
        .await?;
    Ok(reply)
}
