// The offline demo recognizes the example directory and vocabulary in its copy catalog.
// Native target resolution is specified in the architecture document.
const normalize = (value) => value.normalize("NFKC").toLowerCase().replaceAll("\\", "/").trim();
const contains = (text, phrases) => phrases.some((phrase) => mentions(text, phrase));

function mentions(text, name) {
  const value = normalize(name);
  if (!/^[a-z0-9 _.-]+$/.test(value)) return text.includes(value);
  const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?<![a-z0-9_.-])${escaped}(?![a-z0-9_.-])`).test(text);
}

export function coordinatorBinding(selection, models) {
  const ref = !selection || selection === "default" ? models.defaultRef : selection;
  const binding = Object.hasOwn(models.bindings, ref) ? models.bindings[ref] : null;
  return binding?.coordinator && binding.enabled ? { ref, ...binding } : null;
}

function identify(text, catalog) {
  const entries = Object.entries(catalog.directory);
  const paths = [...text.matchAll(/[a-z]:\/[a-z0-9_./-]+/g)].map(([path]) => path.replace(/\/$/, ""));
  const byPath = new Set();
  for (const path of paths) {
    const entry = entries.find(([, info]) => normalize(info.path) === path);
    if (!entry) return { exact: [], candidates: [], ambiguous: true };
    byPath.add(entry[0]);
  }
  const words = paths.reduce((rest, path) => rest.replaceAll(path, " "), text);
  const exact = entries
    .filter(
      ([id, info]) =>
        byPath.has(id) || [catalog.workspaces[id][0], ...info.aliases].some((name) => mentions(words, name)),
    )
    .map(([id]) => id);
  const hinted = entries.filter(([, info]) => contains(words, info.hints)).map(([id]) => id);
  return { exact, candidates: hinted, ambiguous: contains(words, catalog.language.alternatives) };
}

export function requiresLocalSources(instruction, ids, catalog) {
  const refs = identify(normalize(instruction), catalog);
  return [...ids, ...refs.exact, ...refs.candidates].some((id) => catalog.directory[id]?.localOnly);
}

function subjectOf(text, terms) {
  const verbAt = terms.verbs.map((verb) => text.indexOf(normalize(verb))).filter((index) => index >= 0);
  return verbAt.length ? text.slice(0, Math.min(...verbAt)) : "";
}

function resolveNamed(raw, match, catalog) {
  const text = normalize(raw);
  const terms = catalog.language;
  const subject = subjectOf(text, terms);
  const parts = terms.joins.reduce((parts, join) => parts.flatMap((part) => part.split(join)), [subject]);
  if (parts.length > 1) {
    const unresolved = parts.map((part) => identify(part, catalog)).filter((part) => !part.exact.length);
    if (unresolved.length) {
      return {
        kind: "ask",
        ids: [...new Set(unresolved.flatMap((part) => part.candidates))],
        confirmed: identify(subject, catalog).exact,
      };
    }
  }
  if (match.exact.length === 1) {
    const id = match.exact[0];
    const info = catalog.directory[id];
    if ([...info.aliases, info.path, catalog.workspaces[id][0]].some((name) => normalize(name) === text)) {
      return { kind: "status", ids: [id] };
    }
  }
  const clauses = terms.clauses
    .reduce((parts, separator) => parts.flatMap((part) => part.split(separator)), [raw])
    .map((part) => part.trim())
    .filter(Boolean);
  if (clauses.length > 1 && match.exact.length > 1) {
    const instructions = {};
    for (const clause of clauses) {
      const line = normalize(clause);
      const head = identify(subjectOf(line, terms), catalog);
      const target = head.exact.length ? head : identify(line, catalog);
      if (target.ambiguous || target.exact.length !== 1) return { kind: "ask", ids: match.exact };
      const id = target.exact[0];
      instructions[id] = [instructions[id], clause].filter(Boolean).join("\n");
    }
    return { kind: "assign", ids: Object.keys(instructions), instructions };
  }
  const head = identify(subject, catalog);
  if (!head.exact.length && head.candidates.length) return { kind: "ask", ids: head.candidates };
  return { kind: "assign", ids: head.exact.length ? head.exact : match.exact };
}

export function readIntent(goal, raw, catalog) {
  const text = normalize(raw);
  const terms = catalog.language;
  const pending = goal.pendingInput;
  if (pending && contains(text, terms.cancel)) return { kind: "cancel" };
  if (contains(text, terms.approve)) return { kind: "notice", key: "originalApproval" };
  if (contains(text, terms.external)) return { kind: "notice", key: "limitedInput" };
  const match = identify(text, catalog);
  if (contains(text, terms.status)) return { kind: "status", ids: match.exact };
  if (!match.exact.length && (terms.pause.includes(text) || terms.resume.includes(text))) {
    return { kind: "pause", paused: terms.pause.includes(text) };
  }
  if (pending?.reason === "model") return { kind: "pending" };
  if (pending?.reason === "target") {
    const ids = match.exact.filter((id) => !pending.candidates.length || pending.candidates.includes(id));
    if (!match.ambiguous && ids.length === 1 && match.exact.length === 1) {
      return { kind: "assign", ids: [...new Set([...(pending.confirmed ?? []), ...ids])], text: pending.text };
    }
    const singleConfirmed =
      pending.candidates.length === 1 && terms.yes.includes(text.replace(/[\p{P}]+$/gu, "").trim());
    const ordinal = singleConfirmed || contains(text, terms.first) ? 0 : contains(text, terms.second) ? 1 : -1;
    if (!match.ambiguous && !match.exact.length && pending.candidates[ordinal]) {
      return {
        kind: "assign",
        ids: [...new Set([...(pending.confirmed ?? []), pending.candidates[ordinal]])],
        text: pending.text,
      };
    }
    return { kind: "ask", ids: pending.candidates, confirmed: pending.confirmed, text: pending.text };
  }
  if (match.ambiguous) return { kind: "ask", ids: [...new Set([...match.exact, ...match.candidates])] };
  if (contains(text, terms.scope)) return { kind: "notice", key: "scopeNote" };
  if (match.exact.length) return resolveNamed(raw, match, catalog);
  if (contains(text, terms.release)) return { kind: "release" };
  if (contains(text, terms.all) && goal.tasks.length)
    return { kind: "assign", ids: goal.tasks.map((task) => task.id) };
  if (match.candidates.length) return { kind: "ask", ids: match.candidates };
  if (contains(text, terms.pronoun) && goal.lastTargets?.length === 1)
    return { kind: "assign", ids: goal.lastTargets };
  if (contains(text, terms.continuation) && goal.tasks.length === 1)
    return { kind: "assign", ids: [goal.tasks[0].id] };
  return { kind: "ask", ids: [] };
}

export function requestedExecution(text, catalog) {
  const normalized = normalize(text);
  const terms = catalog.language;
  if (contains(normalized, terms.raise)) return { blocked: "awaitGrant" };
  const readonly = contains(normalized, terms.readonly);
  const includesWork = contains(normalized, terms.projectVerbs);
  if (!contains(normalized, terms.modelChange)) return readonly ? { readonly, includesWork } : null;
  const models = Object.entries(catalog.models.bindings).filter(
    ([, model]) => model.enabled && mentions(normalized, model.name),
  );
  return models.length === 1
    ? { nextModel: models[0][0], readonly, includesWork }
    : { blocked: "unknownWorkerModel" };
}
