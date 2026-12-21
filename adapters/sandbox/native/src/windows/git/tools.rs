//! Bounded, path-scoped status, patch and history for the agent. Command
//! arguments never contain caller-chosen revisions, environment or options.
use super::{actions::Action, broker::Host, *};

const WINDOW: usize = 48 * 1024;

fn entry(row: Value, items: &mut Vec<Value>, size: &mut usize, limit: usize) -> bool {
    *size += row.to_string().len();
    if items.len() >= limit || *size > WINDOW {
        return false;
    }
    items.push(row);
    true
}

pub(super) fn read(
    view: &View<'_>,
    host: &Host<'_>,
    action: &Action,
    selected: &str,
) -> Local<Value> {
    let mut result = json!({"path":if selected.is_empty(){"."}else{selected},
        "head":view.head,"scope":"workspace","branch":view.branch,"truncated":false});
    let mut size = 0;
    let mut items = vec![];
    let chosen = format!(":(literal){}", view.selected(selected));
    let targets = [
        "--",
        chosen.as_str(),
        ":(exclude,glob)**/.zeek/**",
        ":(exclude,glob)**/.git/**",
    ];
    match action {
        Action::Status { limit } => {
            let mut args = vec![
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=all",
                "--ignored=no",
                "--no-renames",
                "--ignore-submodules=all",
            ];
            args.extend(targets);
            for raw in host
                .run(&args, MAX_STATUS)?
                .split(|b| *b == 0)
                .filter(|v| !v.is_empty())
            {
                if raw.len() < 4 || raw[2] != b' ' || !raw[..2].is_ascii() {
                    return Err(SOURCE);
                }
                let Some(name) = path(view, &raw[3..])? else {
                    continue;
                };
                if !(selected.is_empty()
                    || name == selected
                    || name
                        .strip_prefix(selected)
                        .is_some_and(|v| v.starts_with('/')))
                {
                    return Err(DENIED);
                }
                let status = std::str::from_utf8(&raw[..2]).map_err(|_| SOURCE)?;
                if !entry(
                    json!({"path":name,"status":status}),
                    &mut items,
                    &mut size,
                    *limit,
                ) {
                    result["truncated"] = json!(true);
                    break;
                }
            }
            result["entries"] = Value::Array(items);
        }
        Action::Diff { kind, context } => {
            let lines = format!("--unified={context}");
            let mut args = vec![
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--no-renames",
                "--ignore-submodules=all",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                &lines,
            ];
            if kind == "staged" {
                args.push("--cached")
            }
            if kind != "unstaged" && !view.head.is_empty() {
                args.push(&view.head);
            }
            args.extend(targets);
            let bytes = host.run(&args, MAX_STATUS)?;
            let n = bytes.len().min(WINDOW);
            result["diff"] = json!(String::from_utf8_lossy(&bytes[..n]));
            result["truncated"] = json!(n < bytes.len());
            result["comparison"] = json!(kind);
            result["includes_untracked"] = json!(false);
        }
        Action::Log { limit, skip } => {
            let max = format!("--max-count={}", limit + 1);
            let from = format!("--skip={skip}");
            if !view.head.is_empty() {
                let mut args = vec![
                    "log",
                    "--no-show-signature",
                    "--no-decorate",
                    "--no-color",
                    "--no-notes",
                    &max,
                    &from,
                    "--format=%H%x00%P%x00%an%x00%aI%x00%s",
                    "-z",
                    &view.head,
                ];
                if !selected.is_empty() || !view.prefix.is_empty() {
                    args.extend(targets)
                } else {
                    args.push("--");
                }
                let bytes = host.run(&args, MAX_STATUS)?;
                let mut rows = bytes
                    .strip_suffix(&[0])
                    .into_iter()
                    .flat_map(|data| data.split(|b| *b == 0));
                while let Some(id) = rows.next() {
                    let mut part = || rows.next().map(String::from_utf8_lossy).ok_or(SOURCE);
                    let item = json!({"id":String::from_utf8_lossy(id),"parents":part()?,"author":part()?,
                        "authored_at":part()?,"subject":part()?});
                    if !entry(item, &mut items, &mut size, *limit) {
                        result["truncated"] = json!(true);
                        break;
                    }
                }
            }
            let next = *skip + items.len() as u64;
            let more = result["truncated"] == true;
            result["next_skip"] =
                json!((more && !items.is_empty() && next <= 10000).then_some(next));
            result["continuation_unavailable"] = if more && items.is_empty() {
                json!("entry_too_large")
            } else if more && next > 10000 {
                json!("offset_limit")
            } else {
                Value::Null
            };
            result["commits"] = Value::Array(items);
        }
        _ => return Err(DENIED),
    }
    Ok(result)
}
