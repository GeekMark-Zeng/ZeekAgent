//! Preflight the complete route product. A join may reference only producers
//! that are known to have run on each possible path.
use super::*;
type Links = BTreeMap<String, BTreeSet<String>>;

fn reachable(start: &str, links: &Links) -> BTreeSet<String> {
    let mut pending = vec![start.to_owned()];
    let mut visited = BTreeSet::new();
    while let Some(name) = pending.pop() {
        if visited.insert(name.clone()) {
            pending.extend(links[&name].iter().cloned())
        }
    }
    visited
}

fn order(graph: &Graph, forward: &Links) -> Result<Vec<String>> {
    let mut counts = graph
        .parents
        .iter()
        .map(|(name, items)| (name.clone(), items.len()))
        .collect::<BTreeMap<_, _>>();
    let mut ready = counts
        .iter()
        .filter_map(|(k, &n)| (n == 0).then_some(k.clone()))
        .collect::<BTreeSet<_>>();
    if ready.len() != 1
        || ready.first().map(String::as_str) != Some(text(&graph.document, "entry")?)
    {
        return Err(Error::Route);
    }
    let mut ordered = Vec::new();
    while let Some(name) = ready.pop_first() {
        for child in &forward[&name] {
            let count = counts.get_mut(child).ok_or(Error::Route)?;
            *count = count.checked_sub(1).ok_or(Error::Loop)?;
            if *count == 0 {
                ready.insert(child.clone());
            }
        }
        ordered.push(name);
    }
    if ordered.len() != graph.inputs.len() {
        return Err(Error::Loop);
    }
    Ok(ordered)
}

fn structure(graph: &mut Graph) -> Result<Links> {
    let doc = &graph.document;
    let blank: Links = graph
        .inputs
        .keys()
        .map(|k| (k.clone(), BTreeSet::new()))
        .collect();
    let mut routes = blank.clone();
    graph.parents = blank.clone();
    for edge in array(&doc["edges"])? {
        let (from, to) = document::endpoints(edge)?;
        if !graph.inputs.contains_key(&from)
            || (!graph.inputs.contains_key(&to) && to != "END")
            || doc["nodes"][&from]["type"] == "branch"
            || !graph.edges.insert((from, to))
        {
            return Err(Error::Route);
        }
    }
    for (name, node) in object(&doc["nodes"])? {
        if node["type"] != "branch" {
            continue;
        }
        let mut options = BTreeSet::from([text(node, "default_to")?.to_string()]);
        for rule in array(&node["rules"])? {
            options.insert(text(rule, "to")?.into());
        }
        for opt in &options {
            if opt != "END" && !graph.inputs.contains_key(opt) {
                return Err(Error::Route);
            }
            graph.edges.insert((name.clone(), opt.clone()));
        }
        routes.insert(name.clone(), options);
    }
    for spec in array(&doc["loops"])? {
        let edge = document::endpoints(&spec["back_edge"])?;
        if !graph.edges.contains(&edge)
            || edge.1 == "END"
            || graph.loops.insert(edge, text(spec, "id")?.into()).is_some()
        {
            return Err(Error::Loop);
        }
    }
    let mut forward = blank;
    for edge in &graph.edges {
        let (from, to) = edge;
        if to == "END" || graph.loops.contains_key(edge) {
            continue;
        }
        graph
            .parents
            .get_mut(to)
            .ok_or(Error::Route)?
            .insert(from.clone());
        forward
            .get_mut(from)
            .ok_or(Error::Route)?
            .insert(to.clone());
    }
    for (key, predecessors) in &graph.parents {
        if predecessors.len() > 1 && doc["nodes"][key].get("join").is_none() {
            return Err(Error::Route);
        }
    }
    let mut entries = BTreeSet::new();
    let mut count = 0;
    for ((source, entry), id) in &graph.loops {
        if !entries.insert(entry) {
            return Err(Error::Loop);
        }
        let mut body = reachable(entry, &forward);
        if !body.contains(source) {
            return Err(Error::Loop);
        }
        let ancestors = reachable(source, &graph.parents);
        body.retain(|v| ancestors.contains(v));
        count += body.len();
        if count > MAX_STEPS {
            return Err(Error::Limit);
        }
        if body
            .iter()
            .any(|node| node != entry && !graph.parents[node].is_subset(&body))
        {
            return Err(Error::Loop);
        }
        if graph.bodies.values().any(|other| {
            !other.is_disjoint(&body)
                && (&body == other || !body.is_subset(other) && !other.is_subset(&body))
        }) {
            return Err(Error::Loop);
        }
        graph.bodies.insert(id.clone(), body);
    }
    routes.retain(|_, v| !v.is_empty());
    Ok(routes)
}

fn scenario(
    graph: &Graph,
    refs: &bindings::References,
    order: &[String],
    choices: &BTreeMap<&str, &str>,
) -> Result<()> {
    let entry = text(&graph.document, "entry")?;
    let selected = |from: &str, to: &str| choices.get(from).is_none_or(|&v| v == to);
    let mut complete: BTreeMap<&str, BTreeSet<&str>> = BTreeMap::new();
    let mut total = 0usize;
    let mut writers = BTreeMap::<&str, Vec<&str>>::new();
    for name in order {
        let node = &graph.document["nodes"][name];
        let parents = &graph.parents[name];
        let mut available: Option<BTreeSet<&str>> = None;
        let mut count = 0;
        for parent in parents {
            let Some(prior) = complete.get(parent.as_str()) else {
                continue;
            };
            if !selected(parent, name) {
                continue;
            }
            count += 1;
            let mut history = prior.clone();
            history.insert(parent);
            match &mut available {
                None => available = Some(history),
                Some(seen) if node["join"] == "all" => seen.extend(history),
                Some(seen) => seen.retain(|value| history.contains(value)),
            }
        }
        if count == 0 && name != entry {
            continue;
        }
        if node["join"] == "all" && count != parents.len() {
            return Err(Error::Route);
        }
        let complete_before = available.unwrap_or_default();
        total = total.saturating_add(complete_before.len());
        if total > MAX_STEPS {
            return Err(Error::Limit);
        }
        if refs.nodes[name]
            .iter()
            .any(|key| !complete_before.contains(key.as_str()))
        {
            return Err(Error::Binding);
        }
        for key in object(&node["state_writes"])?.keys() {
            if matches!(
                graph.document["reducers"][key]["kind"].as_str(),
                Some("merge_disjoint" | "unique_by_id")
            ) {
                continue;
            }
            let prior = writers.entry(key.as_str()).or_default();
            if prior.iter().any(|name| !complete_before.contains(name)) {
                return Err(Error::Conflict);
            }
            prior.push(name);
        }
        complete.insert(name.as_str(), complete_before);
    }
    let repeats = graph
        .loops
        .keys()
        .any(|(from, to)| complete.contains_key(from.as_str()) && selected(from, to));
    let ends = graph.edges.iter().any(|(from, to)| {
        to == "END" && complete.contains_key(from.as_str()) && selected(from, to)
    });
    if !ends && !repeats {
        return Err(Error::Route);
    }
    if !repeats
        && refs
            .finalize
            .iter()
            .any(|k| !complete.contains_key(k.as_str()))
    {
        return Err(Error::Binding);
    }
    Ok(())
}

pub(super) fn check(graph: &mut Graph, refs: &bindings::References) -> Result<()> {
    let choices = structure(graph)?;
    let mut forward: Links = graph
        .inputs
        .keys()
        .map(|k| (k.clone(), BTreeSet::new()))
        .collect();
    for (key, parents) in &graph.parents {
        for parent in parents {
            forward.get_mut(parent).unwrap().insert(key.clone());
        }
    }
    let ordered = order(graph, &forward)?;
    let count = choices
        .values()
        .try_fold(1usize, |n, values| n.checked_mul(values.len()))
        .ok_or(Error::Limit)?;
    if count.saturating_mul(ordered.len() + graph.edges.len() + 1) > MAX_STEPS {
        return Err(Error::Limit);
    }
    let choices = choices
        .iter()
        .map(|(k, v)| (k.as_str(), v.iter().map(String::as_str).collect::<Vec<_>>()))
        .collect::<Vec<_>>();
    for mut index in 0..count {
        let mut active = BTreeMap::new();
        for (name, routes) in &choices {
            active.insert(*name, routes[index % routes.len()]);
            index /= routes.len();
        }
        scenario(graph, refs, &ordered, &active)?;
    }
    Ok(())
}
