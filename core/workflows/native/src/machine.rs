//! A host commits the previous checkpoint and dispatch identity together.
//! Proposals carry no effect authority. Unknown outcomes never advance a node.
use super::*;
use serde::{Deserialize, Serialize};
use std::collections::VecDeque;

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Machine {
    graph: String,
    serial: u64,
    step: u64,
    input: Value,
    state: Value,
    nodes: Value,
    ready: VecDeque<String>,
    waiting: BTreeMap<String, BTreeSet<String>>,
    iterations: BTreeMap<String, u64>,
    resume_loop: Option<String>,
    pause: Option<String>,
    terminated: Option<String>,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Action {
    Automatic,
    Agent,
    Tool,
    Subgraph,
    Approval,
    LoopLimit,
    Failure,
    Completed,
    Terminated,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Step {
    pub action: Action,
    pub node: String,
    pub key: String,
    pub serial: u64,
    pub input: Value,
    pub schema: Value,
    pub prompt: Option<String>,
}

pub enum Answer {
    Automatic,
    Output(Value),
    Failed,
    Decision(Value),
    Unknown,
}

impl Machine {
    pub fn checkpoint(&self) -> Result<Value> {
        let data = serde_json::to_value(self).map_err(|_| Error::Stale)?;
        bounded(&data)?;
        Ok(data)
    }
    pub fn serial(&self) -> u64 {
        self.serial
    }
    pub fn superstep(&self) -> u64 {
        self.step
    }
    pub fn nodes(&self) -> &Value {
        &self.nodes
    }
    pub fn state(&self) -> &Value {
        &self.state
    }
    pub fn ready(&self) -> impl Iterator<Item = &str> {
        self.ready.iter().map(String::as_str)
    }
    pub fn iterations(&self) -> &BTreeMap<String, u64> {
        &self.iterations
    }
    pub fn values(&self) -> Value {
        json!({"input":self.input,"state":self.state,"nodes":self.nodes})
    }
    fn tick(&mut self) -> Result<()> {
        self.serial = self.serial.checked_add(1).ok_or(Error::Limit)?;
        Ok(())
    }
}

fn response_schema(status: &str, output: &Value) -> Value {
    if status == "rejected" || status == "loop" {
        let options = if status == "loop" {
            json!(["continue_once", "terminate"])
        } else {
            json!(["retry", "terminate"])
        };
        json!({"type":"object","properties":{"action":{"enum":options}},"required":["action"],
            "additionalProperties":false})
    } else {
        json!({"oneOf":[
            {"type":"object","properties":{"action":{"enum":["retry","terminate"]}},"required":["action"],
                "additionalProperties":false},
            {"type":"object","properties":{"action":{"const":"replace"},"output":output},
                "required":["action","output"],"additionalProperties":false}
        ]})
    }
}

fn merge(rule: &Value, before: Option<&Value>, after: &Value) -> Result<Value> {
    match rule["kind"].as_str() {
        Some("merge_disjoint") => {
            let mut map = before.map(object).transpose()?.cloned().unwrap_or_default();
            for (key, value) in object(after)? {
                if map.get(key).is_some_and(|v| v != value) {
                    return Err(Error::Conflict);
                }
                map.insert(key.clone(), value.clone());
            }
            Ok(Value::Object(map))
        }
        Some("unique_by_id") => {
            let key = text(rule, "id_field")?;
            let mut entries = Vec::new();
            for row in before
                .map(array)
                .transpose()?
                .into_iter()
                .flatten()
                .chain(array(after)?)
            {
                let id = row
                    .get(key)
                    .filter(|v| v.is_number() || v.is_string())
                    .ok_or(Error::Conflict)?;
                entries.push((id, row));
            }
            let compare = |left: &Value, right: &Value| match (left, right) {
                (Value::String(a), Value::String(b)) => a.cmp(b),
                (Value::String(_), _) => std::cmp::Ordering::Greater,
                (_, Value::String(_)) => std::cmp::Ordering::Less,
                _ => schemas::numeric(left, right).expect("validated numeric identifier"),
            };
            entries.sort_by(|left, right| compare(left.0, right.0));
            let mut result = vec![];
            for (pos, (id, row)) in entries.iter().enumerate() {
                if pos > 0 && compare(id, entries[pos - 1].0).is_eq() {
                    if *row != entries[pos - 1].1 {
                        return Err(Error::Conflict);
                    }
                } else {
                    result.push((*row).clone())
                }
            }
            Ok(Value::Array(result))
        }
        _ => Ok(after.clone()),
    }
}

impl Graph {
    pub fn start(&self, input: Value) -> Result<Machine> {
        bounded(&input)?;
        schemas::validate(&self.input, &input)?;
        Ok(Machine {
            graph: self.document_digest(),
            serial: 0,
            step: 0,
            input,
            state: self.document["initial_state"].clone(),
            nodes: json!({}),
            ready: VecDeque::from([text(&self.document, "entry")?.to_owned()]),
            waiting: BTreeMap::new(),
            iterations: self.bodies.keys().map(|id| (id.clone(), 0)).collect(),
            resume_loop: None,
            pause: None,
            terminated: None,
        })
    }

    pub fn restore(&self, checkpoint: &Value, expected: &str) -> Result<Machine> {
        bounded(checkpoint)?;
        if digest(checkpoint) != expected {
            return Err(Error::Stale);
        }
        let cursor: Machine =
            serde_json::from_value(checkpoint.clone()).map_err(|_| Error::Stale)?;
        self.validate(&cursor)?;
        Ok(cursor)
    }

    fn validate(&self, current: &Machine) -> Result<()> {
        if current.graph != self.document_digest()
            || current.step > current.serial
            || current.iterations.keys().ne(self.bodies.keys())
            || current.ready.iter().any(|n| !self.inputs.contains_key(n))
            || current
                .waiting
                .iter()
                .any(|(key, seen)| self.parents.get(key).is_none_or(|v| !seen.is_subset(v)))
            || current
                .pause
                .as_deref()
                .is_some_and(|v| !matches!(v, "failed" | "rejected"))
        {
            return Err(Error::Stale);
        }
        schemas::validate(&self.input, &current.input)?;
        schemas::validate(&self.state, &current.state)?;
        for (name, output) in object(&current.nodes)? {
            schemas::validate(
                self.outputs.get(name).ok_or(Error::Stale)?,
                output.get("output").ok_or(Error::Stale)?,
            )?;
        }
        Ok(())
    }

    fn loop_gate(&self, name: &str) -> Option<&Value> {
        self.document["loops"]
            .as_array()?
            .iter()
            .find(|v| v["entry"] == name)
    }

    pub fn next(&self, current: &Machine) -> Result<Step> {
        if current.graph != self.document_digest() {
            return Err(Error::Stale);
        }
        let node = current.ready.front().cloned().unwrap_or_default();
        let mut step = Step {
            key: format!("node/{}/{}", current.serial, digest(&json!(node))),
            node: node.clone(),
            serial: current.serial,
            input: Value::Null,
            schema: Value::Null,
            action: Action::Automatic,
            prompt: None,
        };
        if let Some(reason) = &current.terminated {
            step.action = Action::Terminated;
            step.prompt = Some(reason.clone());
            return Ok(step);
        }
        if current.ready.is_empty() {
            if !current.waiting.is_empty() {
                return Err(Error::Route);
            }
            let result = bindings::resolve(&self.document["output_bindings"], &current.values())?;
            schemas::validate(&self.output, &result)?;
            step.action = Action::Completed;
            step.input = result;
            step.schema = self.output.clone();
            return Ok(step);
        }
        let spec = &self.document["nodes"][&node];
        let output = self.outputs.get(&node).ok_or(Error::Stale)?;
        if let Some(status) = &current.pause {
            step.action = Action::Failure;
            step.input = json!({"type":"workflow_node_pause","node_id":node,"status":status});
            step.schema = response_schema(status, output);
            step.prompt = Some(
                if status == "rejected" {
                    "The approval was rejected. Retry or terminate the workflow."
                } else {
                    "The workflow step failed. Retry, replace its result or terminate."
                }
                .into(),
            );
            return Ok(step);
        }
        if let Some(gate) = self.loop_gate(&node) {
            let id = text(gate, "id")?;
            let iterations = current.iterations[id];
            let max = positive(&gate["max_iterations"])?;
            if iterations >= max && current.resume_loop.as_deref() != Some(id) {
                step.action = Action::LoopLimit;
                step.input = json!({"type":"workflow_loop_limit","loop_id":id,"iterations":iterations,
                    "max_iterations":max});
                step.schema = response_schema("loop", output);
                step.prompt =
                    Some("The workflow reached its loop limit. Continue once or terminate.".into());
                return Ok(step);
            }
        }
        step.input = bindings::resolve(&spec["bindings"], &current.values())?;
        schemas::validate(&self.inputs[&node], &step.input)?;
        step.schema = output.clone();
        step.prompt = spec["prompt"].as_str().map(String::from);
        step.action = match text(spec, "type")? {
            "agent" => Action::Agent,
            "subgraph" => Action::Subgraph,
            "approval" => Action::Approval,
            "mcp_tool" => Action::Tool,
            "branch" => Action::Automatic,
            _ => return Err(Error::Document),
        };
        Ok(step)
    }

    pub fn advance(&self, current: &Machine, step: &Step, answer: Answer) -> Result<Machine> {
        if &self.next(current)? != step {
            return Err(Error::Stale);
        }
        if matches!(answer, Answer::Unknown) {
            return Err(Error::Unknown);
        }
        let mut updated = current.clone();
        updated.tick()?;
        let node = &self.document["nodes"][&step.node];
        let mut outcome = "succeeded";
        let value = match (&step.action, answer) {
            (Action::Automatic, Answer::Automatic) => {
                conditions::branch(node, &step.input, &current.state)?
            }
            (Action::Agent | Action::Tool | Action::Subgraph, Answer::Output(v)) => v,
            (Action::Agent | Action::Tool | Action::Subgraph, Answer::Failed) => {
                match node["on_error"]["mode"].as_str() {
                    Some("terminate") => {
                        updated.terminated = Some("A workflow step failed.".into());
                        return Ok(updated);
                    }
                    Some("skip") => {
                        outcome = "skipped";
                        node["on_error"]["replacement_output"].clone()
                    }
                    _ => {
                        updated.pause = Some("failed".into());
                        return Ok(updated);
                    }
                }
            }
            (Action::Approval, Answer::Decision(v)) => {
                schemas::validate(&step.schema, &v)?;
                if !v[text(node, "decision_field")?]
                    .as_bool()
                    .ok_or(Error::Value)?
                {
                    if node["on_reject"] == "pause" {
                        updated.pause = Some("rejected".into())
                    } else {
                        updated.terminated = Some("Workflow approval was rejected.".into())
                    }
                    return Ok(updated);
                }
                v
            }
            (Action::LoopLimit | Action::Failure, Answer::Decision(mut decision)) => {
                schemas::validate(&step.schema, &decision)?;
                match text(&decision, "action")? {
                    "continue_once" => {
                        updated.resume_loop = Some(text(&step.input, "loop_id")?.into());
                        return Ok(updated);
                    }
                    "terminate" => {
                        updated.terminated = Some("Workflow stopped by the user.".into());
                        return Ok(updated);
                    }
                    "retry" => {
                        updated.pause = None;
                        return Ok(updated);
                    }
                    "replace" => {
                        outcome = "replaced";
                        decision["output"].take()
                    }
                    _ => return Err(Error::Value),
                }
            }
            _ => return Err(Error::Stale),
        };
        self.complete(updated, &step.node, value, outcome)
    }

    fn complete(
        &self,
        mut current: Machine,
        name: &str,
        value: Value,
        outcome: &str,
    ) -> Result<Machine> {
        bounded(&value)?;
        schemas::validate(&self.outputs[name], &value)?;
        if current.ready.pop_front().as_deref() != Some(name) {
            return Err(Error::Stale);
        }
        current.pause = None;
        current.resume_loop = None;
        current.step = current.step.checked_add(1).ok_or(Error::Limit)?;
        if let Some(gate) = self.loop_gate(name) {
            let count = current
                .iterations
                .get_mut(text(gate, "id")?)
                .ok_or(Error::Stale)?;
            *count = count.checked_add(1).ok_or(Error::Limit)?;
        }
        let spec = &self.document["nodes"][name];
        let mut roots = current.values();
        roots["output"] = value.clone();
        let writes = bindings::resolve(&spec["state_writes"], &roots)?;
        for (key, v) in object(&writes)? {
            current.state[key] = merge(&self.document["reducers"][key], current.state.get(key), v)?;
        }
        schemas::validate(&self.state, &current.state)?;
        current.nodes[name] = json!({"output":value,"status":outcome,"superstep":current.step});
        let selected = if spec["type"] == "branch" {
            Some(text(&value, "route")?)
        } else {
            None
        };
        if let Some(to) = selected
            && !self.edges.contains(&(name.into(), to.into()))
        {
            return Err(Error::Route);
        }
        for edge in &self.edges {
            let (from, to) = edge;
            if from != name || to == "END" || selected.is_some_and(|s| s != to) {
                continue;
            }
            if let Some(id) = self.loops.get(edge) {
                for node in &self.bodies[id] {
                    current.waiting.remove(node);
                    current.nodes.as_object_mut().unwrap().remove(node);
                }
            } else if self.document["nodes"][to]["join"] == "all" {
                let observed = current.waiting.entry(to.clone()).or_default();
                observed.insert(name.to_owned());
                if observed != &self.parents[to] {
                    continue;
                }
                current.waiting.remove(to);
            }
            if !current.ready.contains(to) {
                current.ready.push_back(to.clone());
            }
        }
        bounded(&current.values())?;
        Ok(current)
    }

    pub fn editable_fields(&self) -> BTreeSet<String> {
        self.state["properties"]
            .as_object()
            .into_iter()
            .flat_map(|map| map.keys())
            .filter(|key| {
                self.document["loops"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .all(|v| v["counter"] != **key)
            })
            .cloned()
            .collect()
    }
    pub fn update(&self, current: &Machine, values: &Value) -> Result<Machine> {
        self.validate(current)?;
        let mut candidate = current.clone();
        let allowed = self.editable_fields();
        if candidate.terminated.is_some()
            || candidate.ready.is_empty()
            || object(values)?.is_empty()
        {
            return Err(Error::Stale);
        }
        for (field, value) in object(values)? {
            if !allowed.contains(field) {
                return Err(Error::Permission);
            }
            candidate.state[field] = value.clone()
        }
        candidate.tick()?;
        self.validate(&candidate)?;
        Ok(candidate)
    }
    /// A debugger replacement belongs to an explicit control request. It is not
    /// exposed to a model and must not resolve a rejected or concurrent question.
    pub fn skip(&self, current: &Machine, node: &str, replacement: Value) -> Result<Machine> {
        let step = self.next(current)?;
        if current.ready.len() != 1
            || step.node != node
            || matches!(
                step.action,
                Action::Failure
                    | Action::LoopLimit
                    | Action::Completed
                    | Action::Terminated
                    | Action::Automatic
            )
        {
            return Err(Error::Stale);
        }
        if step.action == Action::Approval
            && replacement[text(&self.document["nodes"][node], "decision_field")?] != true
        {
            return Err(Error::Permission);
        }
        let mut updated = current.clone();
        updated.tick()?;
        self.complete(updated, node, replacement, "replaced")
    }
}
