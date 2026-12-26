//! Offer references from the observed execution, without granting a verdict.
//! Load the original review's binding, never a workspace-wide substitute for
//! workflow and module reviewers. Publication still rechecks a fresh snapshot.
use super::*;
use zeekagent_storage::delegations::pipeline;
use zeekagent_storage::verification::workflow::Assignment;

pub(super) enum Origin<'a> {
    Workspace,
    Workflow(&'a Assignment),
    Module(&'a pipeline::Review),
}

impl Origin<'_> {
    pub async fn observe(
        &self,
        store: &Store,
        lease: Arc<Lease>,
        original: &Materialized,
        process: &str,
        expected: &str,
    ) -> Result<Option<Value>> {
        let req = call(store, "inspectIssuedAssertions");
        if let Origin::Module(work) = self {
            if work.command().is_some() {
                return Ok(None);
            }
            let actor = (*work).clone();
            let active = store
                .read(move |db| pipeline::material(db, &req, &lease, &actor))
                .await?
                .inspect(store)
                .await?;
            return from_view(active.evidence(), expected, process);
        }
        let workflow = match self {
            Self::Workflow(task) => Some((*task).clone()),
            _ => None,
        };
        let request = original.frozen_request().clone();
        let frozen = store
            .read(move |db| match workflow {
                Some(task) => task.prepare(db, &req, &lease, &request),
                None => verification::prepare(db, &req, &lease, &request),
            })
            .await?;
        let view = frozen.inspect(store).await?;
        from_view(&view, expected, process)
    }
}

fn from_view(view: &Materialized, expected: &str, process: &str) -> Result<Option<Value>> {
    if context(view) != expected {
        return Err(invalid());
    }
    let mut rows = view.available();
    let Some(row) = rows
        .as_array_mut()
        .and_then(|rows| rows.iter_mut().find(|v| v["process_id"] == process))
    else {
        return Ok(None);
    };
    let mut row = row.take();
    let fields = row.as_object_mut().ok_or_else(invalid)?;
    fields.remove("inputs");
    // Keep a large validation from crowding a later observation out of the
    // context. The complete evidence remains in the original signed records.
    if serde_json::to_vec(&row)?.len() > 48 * 1024 {
        return Ok(None);
    }
    Ok(Some(row))
}
