//! Historical projections may retain verified local work, but only for the
//! exact issuer, participant, proposal slot and source hashes used at the time.
use super::*;
use zeekagent_coordination::contribution;
#[cfg(test)]
mod tests;

pub(super) struct Sources<'a> {
    pub goal: &'a str,
    pub input: &'a str,
    pub start: i64,
    pub end: i64,
    pub text: &'a str,
    pub original: &'a str,
    pub participants: &'a [Value],
}

pub(super) struct Label {
    raw: String,
    local: Option<(String, String)>,
}

impl Label {
    pub(super) fn matches(&self, claim: &Value) -> bool {
        claim["requirement"] == self.raw
            || self.local.as_ref().is_some_and(|(text, key)| {
                claim["requirement"] == *text && claim["criterion_id"] == *key
            })
    }
}

impl Sources<'_> {
    fn label(&self, text: &str) -> String {
        if text.chars().count() <= 2048 {
            return text.to_owned();
        }
        format!(
            "{}\u{2026} [{}:{}:{}]",
            text.chars().take(256).collect::<String>(),
            self.input,
            self.start,
            self.end
        )
    }
    fn scoped(&self, task: &str, projection: Option<&str>) -> Result<Label> {
        let local = match projection {
            None => None,
            Some(term) => {
                let id = digest(&json!([self.input, self.start, self.end, self.text, task]))?;
                Some((
                    self.label(term),
                    format!("criterion:{}", id.trim_start_matches("sha256:")),
                ))
            }
        };
        Ok(Label {
            raw: self.label(self.text),
            local,
        })
    }
    pub(super) fn validate(
        &self,
        db: &Connection,
        receivers: &BTreeMap<i64, String>,
        proof: &Value,
        index: i64,
    ) -> Result<Option<Bound>> {
        let Some(owner) = receivers.get(&index) else {
            return Ok(None);
        };
        let peers = proof["independent"].as_object();
        if proof["task_id"] != *owner
            || peers.map_or(0, |p| p.len()) + 1 != receivers.len()
            || receivers.values().collect::<BTreeSet<_>>().len() != receivers.len()
        {
            return Ok(None);
        }
        let names: Vec<_> = self
            .participants
            .iter()
            .filter_map(|p| p["workspace_name"].as_str())
            .collect();
        let term = contribution(self.original, self.text, &names);
        let Some(mut original) =
            verify(db, self.goal, proof, &self.scoped(owner, term.as_deref())?)?
        else {
            return Ok(None);
        };
        for (&slot, task) in receivers {
            if slot == index {
                continue;
            }
            let Some(part) = peers.and_then(|all| all.get(&slot.to_string())) else {
                return Ok(None);
            };
            if part["task_id"] != *task || !part["independent"].is_null() {
                return Ok(None);
            }
            let Some(partial) = verify(db, self.goal, part, &self.scoped(task, term.as_deref())?)?
            else {
                return Ok(None);
            };
            let mut record = partial.proof;
            for key in ["workspace_id", "workspace_name"] {
                record[key] = partial.reference[key].clone();
            }
            crate::configuration::validate_api("HyperWorkspaceEvidence", &record)?;
            original.peers.push(record);
        }
        Ok(Some(original))
    }
}

pub(super) fn synthesis(
    db: &Connection,
    goal: &str,
    prior: &Value,
    results: &mut [Value],
) -> Result<()> {
    if !crate::hyper::validity::supports(db, goal, prior, results)? {
        return Ok(());
    }
    crate::configuration::validate_api("HyperSynthesis", prior)?;
    for item in results
        .iter_mut()
        .filter(|v| v["state"] == "review_required")
    {
        item["synthesis"] = prior.clone();
        item["state"] = json!("coordinator_verified");
    }
    Ok(())
}
