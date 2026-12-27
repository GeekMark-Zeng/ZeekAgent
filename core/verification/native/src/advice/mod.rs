//! Suggestions derived from the bytes already visible to an authorized caller.
//! None of these types are accepted as reads, executed checks, or report witnesses.
use crate::{
    cli::{name, parse},
    measurement::benchmark_name,
};
use rustpython_ast::{Expr, Stmt};
use serde::Serialize;
use serde_json::Value;
use std::collections::BTreeSet;

mod probes;
mod shapes;
#[cfg(test)]
mod tests;

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Probe {
    pub kind: &'static str,
    pub line: usize,
    #[serde(skip_serializing_if = "Value::is_null")]
    pub inputs: Value,
    pub check: &'static str,
}

impl Probe {
    /// Prioritize silent conversion and failed-write risks across files as well as within a file.
    pub fn high_priority(&self) -> bool {
        matches!(
            self.kind,
            "precision_loss" | "mapping_shape" | "commit_on_error"
        )
    }
}

#[derive(Default, Debug, PartialEq)]
pub struct TestGroups {
    pub quick: Vec<String>,
    pub benchmark: Vec<String>,
}

#[derive(Default, Debug, PartialEq)]
pub struct FileAdvice {
    pub probes: Vec<Probe>,
    pub groups: Option<TestGroups>,
}

fn direct(base: &Expr) -> bool {
    name(base) == Some("TestCase")
        || matches!(base, Expr::Attribute(field)
        if field.attr.as_str() == "TestCase" && name(&field.value)==Some("unittest"))
}

fn groups(stem: &str, suite: &[Stmt]) -> Option<TestGroups> {
    if !stem.starts_with("test_") || !stem.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_') {
        return None;
    }
    let mut seen = BTreeSet::new();
    let mut groups = TestGroups::default();
    for node in suite {
        let class = match node {
            Stmt::ClassDef(c) => c,
            Stmt::FunctionDef(f)
                if f.name.as_str() == "load_tests" || f.name.starts_with("test") =>
            {
                return None;
            }
            Stmt::AsyncFunctionDef(f)
                if f.name.as_str() == "load_tests" || f.name.starts_with("test") =>
            {
                return None;
            }
            _ => continue,
        };
        if !seen.insert(class.name.to_string()) {
            return None;
        }
        for item in &class.body {
            let method = match item {
                Stmt::FunctionDef(f) if f.name.starts_with("test") => f,
                Stmt::AsyncFunctionDef(f) if f.name.starts_with("test") => return None,
                _ => continue,
            };
            if !class.decorator_list.is_empty()
                || !class.keywords.is_empty()
                || !matches!(class.bases.as_slice(),[base] if direct(base))
            {
                return None;
            }
            let target = format!("{stem}.{}.{}", class.name, method.name);
            if target.len() > 160
                || !target.is_ascii()
                || !seen.insert(target.clone())
                || seen.len() > 128
            {
                return None;
            }
            if benchmark_name(method.name.as_str()) {
                groups.benchmark.push(target);
            } else {
                groups.quick.push(target);
            }
        }
    }
    if groups.quick.is_empty() || groups.benchmark.is_empty() || groups.benchmark.len() > 8 {
        return None;
    }
    groups.quick.sort();
    groups.benchmark.sort();
    Some(groups)
}

/// Never import or execute a module to discover its tests. Group selectors
/// are restricted to directly named methods inside a known subdirectory.
pub fn python_advice(path: &str, source: &str) -> FileAdvice {
    inspect(path, source, || parse(source))
}

fn inspect(path: &str, source: &str, syntax: impl FnOnce() -> Option<Vec<Stmt>>) -> FileAdvice {
    let Some(stem) = path.rsplit('/').next().and_then(|s| s.strip_suffix(".py")) else {
        return FileAdvice::default();
    };
    if path.contains(['*', '?', '[', ']']) || !crate::path(path) || source.len() > 256 * 1024 {
        return FileAdvice::default();
    }
    let test_file = crate::regression::test_source(path);
    let examples = source.len() <= 128 * 1024 && (!test_file || source.contains("sqlite3"));
    let split = path.contains('/') && stem.starts_with("test_");
    if !split && !examples {
        return FileAdvice::default();
    }
    let Some(suite) = syntax() else {
        return FileAdvice::default();
    };
    let groups = split.then(|| groups(stem, &suite)).flatten();
    let probes = if examples {
        probes::inspect(source, suite, test_file)
    } else {
        vec![]
    };
    FileAdvice { probes, groups }
}
