//! Successful verbose unittest output supplies the identity. A named test
//! must resolve uniquely, including when progress output used a legacy alias.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

use regex::Regex;
use serde_json::json;

use crate::{ExecutionOutput, Facts, Manifest, ProcessReceipt, cli, digest};

fn identifier(value: &str) -> bool {
    let mut chars = value.chars();
    chars
        .next()
        .is_some_and(|ch| ch == '_' || ch.is_alphabetic())
        && chars.all(|ch| ch == '_' || ch.is_alphanumeric())
}

pub fn passing_unittests(stderr: &str) -> BTreeMap<String, (usize, usize)> {
    let mut successful = BTreeMap::new();
    let mut seen = BTreeSet::new();
    let mut lines = stderr.split_inclusive('\n').peekable();
    let mut offset = 0;
    while let Some(raw) = lines.next() {
        offset += raw.len();
        let line = raw.trim_end_matches(['\r', '\n']);
        let Some((name, rest)) = line.split_once(" (") else {
            continue;
        };
        let Some((owner, tail)) = rest.split_once(')') else {
            continue;
        };
        if !name.starts_with("test_")
            || name.len() > 8192
            || owner.len() > 32_768
            || !identifier(name)
            || !owner.split('.').all(identifier)
        {
            continue;
        }
        let parts: Vec<_> = owner.split('.').collect();
        if parts.len() < 2 {
            continue;
        }
        let method = if parts.len() >= 3 && parts.last() == Some(&name) {
            owner.to_owned()
        } else if parts.last().is_some_and(|n| n.starts_with("test_")) {
            continue;
        } else {
            format!("{owner}.{name}")
        };
        if method.chars().count() > 2048 {
            continue;
        }
        let marker = if tail.is_empty() {
            let Some(next) = lines.peek() else { continue };
            let short = next.trim_end_matches(['\r', '\n']);
            if short.starts_with("test_") && short.contains(" (") {
                continue;
            }
            let Some((description, _)) = short.split_once(" ... ") else {
                continue;
            };
            if description.is_empty() || description.chars().count() > 1024 {
                continue;
            }
            let start = offset + description.len();
            offset += next.len();
            let status = lines.next().unwrap().trim_end_matches(['\r', '\n']);
            (start, &status[description.len()..])
        } else {
            (offset - raw.len() + line.len() - tail.len(), tail)
        };
        if !marker.1.starts_with(" ... ") {
            continue;
        }
        if !seen.insert(method.clone()) {
            successful.remove(&method);
        } else if marker.1 == " ... ok" {
            successful.insert(method, (marker.0, marker.0 + 5));
        }
    }
    successful
}

pub fn launch_reference(
    record: &ProcessReceipt,
    stderr: &str,
    method: &str,
    entry: &str,
    count: u8,
) -> String {
    LaunchBinding {
        run_id: &record.scope.run_id,
        generation: record.scope.generation,
        invocation_id: &record.actor.invocation_id,
        process_id: &record.process_id,
        operation_id: &record.operation_id,
        command_digest: &record.command_digest,
    }
    .reference(stderr, method, entry, count)
}

/// Data committed by the trusted process adapter. Never accept OS intervals
/// from user code, an artifact, an imported report or model output.
pub struct LaunchBinding<'a> {
    pub run_id: &'a str,
    pub generation: u64,
    pub invocation_id: &'a str,
    pub process_id: &'a str,
    pub operation_id: &'a str,
    pub command_digest: &'a str,
}

impl LaunchBinding<'_> {
    fn node_ref(&self, stdout: &str, file: &str, entry: &str, ordinal: usize) -> String {
        digest(&json!([
            "node-suite-child/1",
            self.run_id,
            self.generation,
            self.invocation_id,
            self.process_id,
            self.operation_id,
            self.command_digest,
            stdout,
            file,
            entry,
            ordinal
        ]))
    }

    /// A file-level witness comes from a completed direct child of a test
    /// worker in the restricted job. Script text or output alone cannot add one.
    pub fn node_references(
        &self,
        stdout: &[u8],
        launches: &[(String, String)],
    ) -> BTreeSet<String> {
        if launches.is_empty() || launches.len() > 1024 || stdout.len() > 16 * 1024 * 1024 {
            return BTreeSet::new();
        }
        let hash = crate::bytes_digest(stdout);
        let mut counts = BTreeMap::new();
        let mut refs = BTreeSet::new();
        for (file, entry) in launches {
            if !crate::path(file)
                || !crate::path(entry)
                || !crate::javascript::script(file)
                || !crate::javascript::script(entry)
                || file == entry
            {
                return BTreeSet::new();
            }
            let ordinal = counts.entry((file, entry)).or_insert(0usize);
            *ordinal += 1;
            refs.insert(self.node_ref(&hash, file, entry, *ordinal));
        }
        refs
    }

    fn reference(&self, stderr: &str, method: &str, entry: &str, count: u8) -> String {
        digest(&json!([
            "unittest-child/1",
            self.run_id,
            self.generation,
            self.invocation_id,
            self.process_id,
            self.operation_id,
            self.command_digest,
            stderr,
            method,
            entry,
            count
        ]))
    }

    pub fn references(
        &self,
        stderr: &[u8],
        intervals: &[(String, usize, usize)],
    ) -> BTreeSet<String> {
        if intervals.is_empty() || intervals.len() > 1024 || stderr.len() > 16 * 1024 * 1024 {
            return BTreeSet::new();
        }
        let Ok(text) = std::str::from_utf8(stderr) else {
            return BTreeSet::new();
        };
        let hash = crate::bytes_digest(stderr);
        let mut ordered: Vec<_> = intervals.iter().collect();
        ordered.sort_unstable_by_key(|event| event.1);
        let mut output = BTreeSet::new();
        for (method, (start, end)) in passing_unittests(text) {
            if method.chars().count() > 256 {
                continue;
            }
            let from = ordered.partition_point(|row| row.1 < start);
            let to = ordered.partition_point(|row| row.1 <= end);
            let mut counts = BTreeMap::<&str, u8>::new();
            for (entry, left, right) in &ordered[from..to] {
                if left <= right && *right <= end && crate::path(entry) && entry.ends_with(".py") {
                    let count = counts.entry(entry).or_default();
                    *count = (*count + 1).min(2);
                }
            }
            for (entry, count) in counts {
                output.insert(self.reference(&hash, &method, entry, count));
            }
        }
        output
    }
}

pub(crate) fn python_arguments(record: &ProcessReceipt) -> Option<Vec<&str>> {
    let args = &record.arguments;
    let program = args["program"]
        .as_str()?
        .rsplit(['\\', '/'])
        .next()?
        .to_ascii_lowercase();
    static PYTHON: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^python(?:[0-9]+(?:\.[0-9]+)*)?(?:\.exe)?$").unwrap());
    if !PYTHON.is_match(&program) || !args["command"].is_null() {
        return None;
    }
    let argv = args["argv"]
        .as_array()?
        .iter()
        .map(|v| v.as_str())
        .collect::<Option<Vec<_>>>()?;
    let argv = argv.strip_prefix(&["-B"]).unwrap_or(&argv);
    let tests = argv.strip_prefix(&["-m", "unittest"])?;
    if !tests.iter().any(|a| {
        *a == "--verbose"
            || a.strip_prefix("-v")
                .is_some_and(|tail| tail.trim_matches('v').is_empty())
    }) {
        return None;
    }
    Some(tests.to_vec())
}

#[derive(Clone, Debug)]
pub struct NamedTest {
    pub canonical: String,
    pub launches: u8,
}

#[derive(Default)]
pub struct TestIndex {
    names: BTreeMap<(String, String), Option<NamedTest>>,
    node_checks: BTreeMap<(String, String), (bool, bool)>,
    unittest: bool,
}

impl TestIndex {
    pub(crate) fn node_check(&self, path: &str, name: &str) -> Option<(bool, bool)> {
        self.node_checks.get(&(path.into(), name.into())).copied()
    }
    pub fn get(&self, path: &str, name: &str) -> Option<&NamedTest> {
        self.names
            .get(&(path.to_owned(), name.to_owned()))?
            .as_ref()
    }

    /// The file is already part of the witness. Strip only the unittest
    /// package prefix that depends on the discovery root. Receipt checks,
    /// measurement selectors and public references use the full spelling.
    pub(crate) fn witness_name<'a>(&self, test: &'a NamedTest) -> &'a str {
        let name = test.canonical.as_str();
        if self.unittest
            && let Some((prefix, _)) = name.rmatch_indices('.').nth(2)
        {
            &name[prefix + 1..]
        } else {
            name
        }
    }

    /// Include collisions explicitly: an ambiguous suffix in one source
    /// must not resolve to a different file with the same short spelling.
    pub(crate) fn spellings(&self) -> impl Iterator<Item = (&str, &str, bool)> {
        self.names
            .iter()
            .map(|((path, name), test)| (path.as_str(), name.as_str(), test.is_some()))
    }

    pub(crate) fn sources(&self) -> impl Iterator<Item = (&str, &str)> {
        self.names.iter().filter_map(|((path, name), item)| {
            item.as_ref()
                .filter(|method| method.canonical == *name)
                .map(|_| (path.as_str(), name.as_str()))
        })
    }

    pub fn passed(&self) -> BTreeSet<&str> {
        self.names
            .values()
            .flatten()
            .map(|row| row.canonical.as_str())
            .collect()
    }

    pub fn observe(
        record: &ProcessReceipt,
        manifest: &Manifest,
        facts: &Facts,
        entry: Option<&str>,
    ) -> Self {
        let mut result = Self::default();
        let ExecutionOutput::Command {
            stderr,
            stderr_digest,
            stdout,
            stdout_digest,
            complete: true,
            launch_refs,
        } = &record.output
        else {
            return result;
        };
        if !record.successful()
            || stderr.len() > 16 * 1024 * 1024
            || stdout.len() > 16 * 1024 * 1024
            || crate::bytes_digest(stderr.as_bytes()) != *stderr_digest
            || crate::bytes_digest(stdout.as_bytes()) != *stdout_digest
            || manifest.digest() != record.input_digest
            || launch_refs.len() > 1024
        {
            return result;
        }
        if python_arguments(record).is_none() {
            result.observe_node(record, manifest, facts, stdout, entry);
            return result;
        }
        result.unittest = true;
        let shadows = module_shadows(manifest.files.keys().map(String::as_str));
        let mut modules: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
        for path in manifest.files.keys() {
            if let Some(stem) = path
                .rsplit('/')
                .next()
                .and_then(|name| name.strip_suffix(".py"))
            {
                modules.entry(stem).or_default().push(path);
            }
        }
        let mut cache = BTreeMap::new();
        for canonical in passing_unittests(stderr).into_keys() {
            let mut fields = canonical.rsplit('.');
            let (Some(method), Some(class), Some(module)) =
                (fields.next(), fields.next(), fields.next())
            else {
                continue;
            };
            let Some([path]) = modules.get(module).map(Vec::as_slice) else {
                continue;
            };
            if shadows.contains(&path.to_ascii_lowercase()) {
                continue;
            }
            if !(module.starts_with("test_")
                || module.ends_with("_test")
                || path.contains("tests/"))
            {
                continue;
            }
            let Some(source) = facts
                .sources
                .get(*path)
                .filter(|v| manifest.files[*path].matches(v.as_bytes()))
            else {
                continue;
            };
            let candidates = cache
                .entry(*path)
                .or_insert_with(|| cli::analyze(source, path, entry));
            let Some(candidate) = candidates.get(&(class.to_owned(), method.to_owned())) else {
                continue;
            };
            let observed = entry
                .filter(|key| manifest.files.contains_key(*key))
                .and_then(|entry| {
                    [2, 1].into_iter().find(|&count| {
                        launch_refs.contains(&launch_reference(
                            record,
                            stderr_digest,
                            &canonical,
                            entry,
                            count,
                        ))
                    })
                })
                .unwrap_or(0);
            let names = BTreeSet::from([
                canonical.clone(),
                method.into(),
                format!("{class}.{method}"),
                format!("{module}.{method}"),
                format!("{module}.{class}.{method}"),
            ]);
            for name in names {
                let test = NamedTest {
                    canonical: canonical.clone(),
                    launches: observed.min(*candidate),
                };
                let key = ((*path).to_owned(), name);
                result
                    .names
                    .entry(key)
                    .and_modify(|old| *old = None)
                    .or_insert(Some(test));
            }
        }
        result
    }

    fn observe_node(
        &mut self,
        record: &ProcessReceipt,
        manifest: &Manifest,
        facts: &Facts,
        stdout: &str,
        entry: Option<&str>,
    ) {
        let Some(runner) = NodeRunner::parse(record) else {
            return;
        };
        let Some(names) = passed_node(stdout) else {
            return;
        };
        if names.is_empty() {
            return;
        }
        let mut limits = (4 * 1024 * 1024usize, 128usize);
        let mut candidates = BTreeMap::new();
        for (path, file) in &manifest.files {
            if !runner.includes(path) {
                continue;
            }
            let Some(text) = facts
                .sources
                .get(path)
                .filter(|s| file.matches(s.as_bytes()))
            else {
                return;
            };
            if limits.1 == 0 || text.len() > limits.0 {
                return;
            }
            limits.0 -= text.len();
            limits.1 -= 1;
            let Some(suite) = crate::javascript::methods(text, path, &runner.cwd, entry) else {
                return;
            };
            for (name, method) in suite {
                if names.get(&name) != Some(&true) {
                    continue;
                }
                candidates
                    .entry(name)
                    .and_modify(|slot| *slot = None)
                    .or_insert_with(|| method.filter(|v| v.checked).map(|v| (path, v)));
            }
        }
        let mut needed = BTreeMap::new();
        for (path, method) in candidates.values().flatten() {
            let (expected, methods) = needed.entry(*path).or_insert((0usize, 0usize));
            *expected += usize::from(method.launches);
            *methods += usize::from(method.launches > 0);
        }
        let observed = needed
            .into_iter()
            .map(|(path, (expected, methods))| {
                let count = entry
                    .filter(|key| manifest.files.contains_key(*key))
                    .map_or(0, |key| node_launch_count(record, path, key));
                (
                    path,
                    if count >= expected {
                        2
                    } else if methods == 1 {
                        count as u8
                    } else {
                        0
                    },
                )
            })
            .collect::<BTreeMap<_, _>>();
        for (name, item) in candidates {
            if let Some((path, method)) = item {
                let launches = method.launches.min(observed[path]);
                self.node_checks.insert(
                    (path.clone(), name.clone()),
                    (method.checked, method.transition),
                );
                self.names.insert(
                    (path.clone(), name.clone()),
                    Some(NamedTest {
                        canonical: name,
                        launches,
                    }),
                );
            }
        }
    }
}

pub(crate) struct NodeRunner {
    pub cwd: String,
    files: BTreeSet<String>,
}

pub(crate) fn node_launch_count(record: &ProcessReceipt, file: &str, entry: &str) -> usize {
    let ExecutionOutput::Command {
        stdout_digest,
        launch_refs,
        ..
    } = &record.output
    else {
        return 0;
    };
    let binding = LaunchBinding {
        run_id: &record.scope.run_id,
        generation: record.scope.generation,
        invocation_id: &record.actor.invocation_id,
        process_id: &record.process_id,
        operation_id: &record.operation_id,
        command_digest: &record.command_digest,
    };
    (1..=launch_refs.len())
        .take_while(|&n| launch_refs.contains(&binding.node_ref(stdout_digest, file, entry, n)))
        .count()
}

impl NodeRunner {
    /// A direct script can finish successfully without running a single
    /// registered test. This selector is for diagnostics only. In particular
    /// it must never feed the assertion recorder or launch accounting.
    pub(crate) fn explicit_suite(record: &ProcessReceipt) -> Option<String> {
        let args = &record.arguments;
        let argv = args["argv"].as_array()?;
        let path = match argv.as_slice() {
            [file]
                if args["command"].is_null()
                    && matches!(args["program"].as_str(), Some("node" | "node.exe")) =>
            {
                let file = file.as_str()?;
                if file.starts_with('-') {
                    return None;
                }
                format!("{}{}", Self::directory(args)?, normalized(file)?)
            }
            _ => {
                let mut runner = Self::parse(record)?;
                if runner.files.len() != 1 {
                    return None;
                }
                runner.files.pop_first()?
            }
        };
        (crate::javascript::script(&path) && crate::regression::test_source(&path)).then_some(path)
    }

    fn directory(args: &serde_json::Value) -> Option<String> {
        Some(match args.get("cwd") {
            None => String::new(),
            Some(v) if v == "." => String::new(),
            Some(v) => format!("{}/", normalized(v.as_str()?)?),
        })
    }

    pub fn parse(record: &ProcessReceipt) -> Option<Self> {
        let args = &record.arguments;
        let program = args["program"].as_str()?.rsplit(['\\', '/']).next()?;
        let argv = args["argv"].as_array()?;
        if !matches!(program, "node" | "node.exe")
            || argv.first()? != "--test"
            || !args["command"].is_null()
            || argv.len() > 256
        {
            return None;
        }
        let cwd = Self::directory(args)?;
        let mut files = BTreeSet::new();
        for value in &argv[1..] {
            let arg = value.as_str()?;
            if matches!(arg, "--test-reporter=tap" | "--test-reporter=spec")
                || arg
                    .strip_prefix("--test-name-pattern=")
                    .is_some_and(|v| !v.is_empty())
            {
                continue;
            }
            let name = normalized(arg)?;
            if arg.starts_with('-')
                || !crate::javascript::script(&name)
                || !files.insert(format!("{cwd}{name}"))
            {
                return None;
            }
        }
        Some(Self { cwd, files })
    }
    pub fn includes(&self, path: &str) -> bool {
        if !self.files.is_empty() {
            return self.files.contains(path);
        }
        let Some(name) = path.strip_prefix(&self.cwd) else {
            return false;
        };
        if !crate::javascript::script(name) || name.split('/').any(|c| c == "node_modules") {
            return false;
        }
        let file = name.rsplit('/').next().unwrap_or(name);
        let stem = file.rsplit_once('.').map_or(file, |(s, _)| s);
        stem == "test"
            || stem.starts_with("test-")
            || [".test", "-test", "_test", ".spec"]
                .iter()
                .any(|end| stem.ends_with(end))
            || name.split('/').any(|c| c == "test")
    }
}

fn normalized(raw: &str) -> Option<String> {
    let normalized = raw.replace('\\', "/");
    let value = normalized.strip_prefix("./").unwrap_or(&normalized);
    crate::path(value).then(|| value.to_owned())
}

fn passed_node(stdout: &str) -> Option<BTreeMap<String, bool>> {
    static TAP: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^(ok|not ok) \d+ - (.+)$").unwrap());
    static SPEC: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^([\u2714\u2716\ufe63]) (.+) \([0-9.]+ms\)$").unwrap());
    let mut result = BTreeMap::new();
    for line in stdout.lines() {
        let (label, skipped) = line
            .split_once(" # ")
            .map_or((line, false), |(title, _)| (title, true));
        let Some(caps) = TAP.captures(label).or_else(|| SPEC.captures(label)) else {
            continue;
        };
        let name = &caps[2];
        if result.len() > 4096 || name.len() > 2048 {
            return None;
        }
        let valid = !skipped && matches!(&caps[1], "ok" | "\u{2714}");
        result
            .entry(name.to_owned())
            .and_modify(|v| *v = false)
            .or_insert(valid);
    }
    Some(result)
}

/// A dotted unittest name is insufficient when a package or compiled
/// counterpart may have been selected instead of the inspected source.
/// Compare paths case-insensitively on the Windows execution backend.
pub fn module_shadows<'a>(files: impl Iterator<Item = &'a str>) -> BTreeSet<String> {
    let mut shadows = BTreeSet::new();
    for file in files {
        let path = file.to_ascii_lowercase();
        let (dir, base) = path.rsplit_once('/').unwrap_or(("", &path));
        let Some((module, _)) = base.split_once('.') else {
            continue;
        };
        let compiled = base.ends_with(".pyd") || base.ends_with(".pyc") || base.ends_with(".so");
        if !(compiled || base == "__init__.py") {
            continue;
        }
        let dir = dir
            .strip_suffix("/__pycache__")
            .unwrap_or(if dir == "__pycache__" { "" } else { dir });
        if module == "__init__" && !dir.is_empty() {
            shadows.insert(format!("{dir}.py"));
        } else if compiled {
            shadows.insert(if dir.is_empty() {
                format!("{module}.py")
            } else {
                format!("{dir}/{module}.py")
            });
        }
    }
    shadows
}
