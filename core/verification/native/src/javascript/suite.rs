//! Map real test runner names to unambiguous top-level registrations in
//! the captured file. Comments, lookalike helpers and log text are not tests.
use super::{Source, children, field, only, unwrap};
use std::collections::{BTreeMap, BTreeSet};
use tree_sitter::Node;
mod checks;

#[derive(Default, Debug, Clone, Copy)]
pub(crate) struct Method {
    pub launches: u8,
    pub clocks: u8,
    pub checked: bool,
    pub transition: bool,
}

pub(crate) type Suite = BTreeMap<String, Option<Method>>;

#[derive(Default)]
struct Imports<'a> {
    names: BTreeMap<&'a str, (&'a str, &'a str)>,
    blocked: BTreeSet<&'a str>,
    scopes: BTreeMap<usize, BTreeSet<&'a str>>,
}

impl<'a> Imports<'a> {
    fn register(&mut self, name: &'a str, module: &'a str, field: &'a str) {
        if self.names.insert(name, (module, field)).is_some() {
            self.blocked.insert(name);
        }
    }

    fn bind(&mut self, s: &Source<'a>, declaration: Node<'a>) {
        if declaration.kind() == "import_statement" {
            let Some(module) = s.module(declaration) else {
                return;
            };
            let Some(clause) = children(declaration).find(|n| n.kind() == "import_clause") else {
                return;
            };
            for child in children(clause) {
                match child.kind() {
                    "identifier" => self.register(s.value(child), module, ""),
                    "namespace_import" => {
                        if let Some(name) = only(child) {
                            self.register(s.value(name), module, "*");
                        }
                    }
                    "named_imports" => {
                        for item in children(child) {
                            if let Some(name) = field(item, "name") {
                                let local = field(item, "alias").unwrap_or(name);
                                self.register(s.value(local), module, s.value(name));
                            }
                        }
                    }
                    _ => (),
                }
            }
        } else if declaration.kind() == "lexical_declaration"
            && field(declaration, "kind").is_some_and(|k| k.kind() == "const")
        {
            for binding in children(declaration) {
                let (Some(name), Some(value)) = (field(binding, "name"), field(binding, "value"))
                else {
                    continue;
                };
                let Some(module) = s.module(value) else {
                    continue;
                };
                match name.kind() {
                    "identifier" => self.register(s.value(name), module, ""),
                    "object_pattern" => {
                        for key in children(name) {
                            match key.kind() {
                                "shorthand_property_identifier_pattern" => {
                                    self.register(s.value(key), module, s.value(key))
                                }
                                "pair_pattern" => {
                                    if let (Some(property), Some(local)) =
                                        (field(key, "key"), field(key, "value"))
                                    {
                                        self.register(s.value(local), module, s.value(property));
                                    }
                                }
                                _ => (),
                            }
                        }
                    }
                    _ => (),
                }
            }
        }
    }

    fn shadow(&mut self, s: &Source<'a>, scope: Node<'a>, pattern: Node<'a>) {
        match pattern.kind() {
            "identifier" | "shorthand_property_identifier_pattern" => {
                self.scopes
                    .entry(scope.id())
                    .or_default()
                    .insert(s.value(pattern));
            }
            "object_pattern" | "array_pattern" | "rest_pattern" => {
                for item in children(pattern) {
                    self.shadow(s, scope, item);
                }
            }
            "assignment_pattern" | "object_assignment_pattern" | "pair_pattern" => {
                if let Some(binding) = field(pattern, "left").or_else(|| field(pattern, "value")) {
                    self.shadow(s, scope, binding);
                }
            }
            _ => (),
        }
    }

    fn local_scope(&self, name: &str, mut scope: Node<'a>) -> Option<usize> {
        loop {
            if self
                .scopes
                .get(&scope.id())
                .is_some_and(|locals| locals.contains(name))
            {
                return Some(scope.id());
            }
            scope = scope.parent()?;
        }
    }

    fn hidden(&self, name: &str, scope: Node<'a>) -> bool {
        self.blocked.contains(name) || self.local_scope(name, scope).is_some()
    }

    fn resolve<'b>(&self, name: &'b str, site: Node<'a>) -> Option<(&'a str, &'b str)>
    where
        'a: 'b,
    {
        let (root, method) = name.split_once('.').unwrap_or((name, ""));
        if self.hidden(root, site) {
            return None;
        }
        let &(module, member) = self.names.get(root)?;
        if method.is_empty() {
            if member == "*" {
                return None;
            }
            Some((module, member))
        } else if member.is_empty() || member == "*" {
            Some((module, method))
        } else {
            None
        }
    }
}

fn suite(s: &Source<'_>, file: &str, cwd: &str, entry: Option<&str>) -> Suite {
    let mut imports = Imports::default();
    let Some(&root) = s.nodes.first() else {
        return Suite::new();
    };
    for decl in children(root) {
        imports.bind(s, decl);
    }
    for &node in &s.nodes {
        if matches!(
            node.kind(),
            "function_declaration" | "class_declaration" | "variable_declarator"
        ) && (node.parent() == Some(root)
            || node.parent().and_then(|n| n.parent()) == Some(root))
            && let Some(name) = field(node, "name").map(|n| s.value(n))
            && matches!(
                name,
                "process" | "__dirname" | "__filename" | "URL" | "require" | "performance"
            )
            && !matches!(
                (name, imports.names.get(name)),
                ("process", Some(("node:process" | "process", "" | "*")))
                    | (
                        "performance",
                        Some(("node:perf_hooks" | "perf_hooks", "performance"))
                    )
                    | ("URL", Some(("node:url" | "url", "URL")))
            )
        {
            imports.blocked.insert(name);
        }
        match node.kind() {
            "formal_parameters" => {
                if let Some(scope) = node.parent() {
                    for variable in children(node) {
                        imports.shadow(s, scope, variable);
                    }
                }
            }
            "arrow_function" | "catch_clause" => {
                if let Some(name) = field(node, "parameter") {
                    imports.shadow(s, node, name);
                }
            }
            "function_expression" | "class" => {
                if let Some(name) = field(node, "name") {
                    imports.shadow(s, node, name);
                }
            }
            "for_in_statement" => {
                if let Some(binding) = field(node, "left") {
                    imports.shadow(s, node, binding);
                }
            }
            "variable_declarator" if node.parent().and_then(|p| p.parent()) != Some(root) => {
                if let (Some(name), Some(mut scope)) =
                    (field(node, "name"), node.parent().and_then(|p| p.parent()))
                {
                    let local = node
                        .parent()
                        .is_some_and(|p| p.kind() == "lexical_declaration");
                    while let Some(parent) = scope.parent() {
                        if matches!(
                            scope.kind(),
                            "arrow_function" | "function_declaration" | "function_expression"
                        ) || local
                            && matches!(
                                scope.kind(),
                                "statement_block" | "for_statement" | "for_in_statement"
                            )
                        {
                            break;
                        }
                        scope = parent;
                    }
                    imports.shadow(s, scope, name);
                }
            }
            "function_declaration" | "class_declaration" if node.parent() != Some(root) => {
                if let (Some(name), Some(scope)) = (field(node, "name"), node.parent()) {
                    imports.shadow(s, scope, name);
                }
            }
            _ => (),
        }
        let binding = match node.kind() {
            "assignment_expression" | "augmented_assignment_expression" => field(node, "left"),
            "update_expression" => field(node, "argument"),
            _ => None,
        };
        if let Some(name) = binding
            && let Some(base) = s.value(name).split(['.', '[']).next()
        {
            imports.blocked.insert(base);
        }
    }
    let mut result = Suite::new();
    let mut context = checks::Context::new(s, &imports, file, cwd, entry);
    for statement in children(root).filter(|n| n.kind() == "expression_statement") {
        let Some(call) = only(statement) else {
            continue;
        };
        let Some(("node:test", "" | "test" | "it")) =
            s.callee(call).and_then(|name| imports.resolve(name, call))
        else {
            continue;
        };
        let Some(args) = field(call, "arguments") else {
            continue;
        };
        let args = children(args).collect::<Vec<_>>();
        let Some(title) = args.first().and_then(|name| s.string(*name)) else {
            continue;
        };
        if title.is_empty() || title.len() > 2048 || title.chars().any(char::is_control) {
            continue;
        }
        let callback = match args.as_slice() {
            [_, callback] => Some(*callback),
            [_, options, callback]
                if options.kind() == "object"
                    && children(*options).all(|p| {
                        p.kind() == "pair"
                            && field(p, "key")
                                .is_some_and(|k| matches!(s.value(k), "timeout" | "signal"))
                    }) =>
            {
                Some(*callback)
            }
            _ => None,
        };
        let method = callback
            .and_then(unwrap)
            .filter(|f| matches!(f.kind(), "arrow_function" | "function_expression"))
            .map(|callback| context.inspect(callback));
        result
            .entry(title.to_owned())
            .and_modify(|slot| *slot = None)
            .or_insert(method);
    }
    result
}

pub(crate) fn methods(text: &str, file: &str, cwd: &str, entry: Option<&str>) -> Option<Suite> {
    super::parse(text, |s| Some(suite(&s, file, cwd, entry)))
}
