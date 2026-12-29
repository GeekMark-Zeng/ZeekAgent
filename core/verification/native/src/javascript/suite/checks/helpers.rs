//! Resolve local calls by lexical scope. A returned function is inert until
//! the test actually calls its immutable binding on a reachable path.
use super::{Context, Node, children, field, only, unwrap};
use std::collections::BTreeMap;

fn function(node: Node<'_>) -> bool {
    matches!(node.kind(), "arrow_function" | "function_expression")
}

fn return_value(helper: Node<'_>) -> Option<Node<'_>> {
    if helper.child(0)?.kind() == "async" {
        return None;
    }
    let body = unwrap(field(helper, "body")?)?;
    let value = if body.kind() == "statement_block" {
        // Only one final return. Do not speculate about exits in nested
        // branches or about a mutated object built up through assignments.
        let mut statements = children(body);
        let last = statements.next_back()?;
        if last.kind() != "return_statement"
            || statements
                .any(|s| !matches!(s.kind(), "lexical_declaration" | "expression_statement"))
        {
            return None;
        }
        unwrap(only(last)?)?
    } else {
        body
    };
    Some(value)
}

type Members<'a> = BTreeMap<&'a str, Node<'a>>;

impl<'a> Context<'a, '_> {
    pub(super) fn helper(&self, name: &'a str, site: Node<'a>) -> Option<Node<'a>> {
        if self.imports.blocked.contains(name) {
            return None;
        }
        match self.imports.local_scope(name, site) {
            Some(scope) => self.locals.get(&(scope, name)),
            None => self.helpers.get(name),
        }
        .copied()
    }

    fn members(&self, node: Node<'a>) -> Option<Members<'a>> {
        if node.kind() != "object" {
            return None;
        }
        let mut object = BTreeMap::new();
        for member in children(node) {
            let (key, value) = match member.kind() {
                "shorthand_property_identifier" => (member, member),
                "pair" => {
                    let key = field(member, "key")?;
                    if key.kind() != "property_identifier" {
                        return None;
                    }
                    (key, unwrap(field(member, "value")?)?)
                }
                _ => return None,
            };
            let name = self.s.value(key);
            if name == "__proto__" || object.insert(name, value).is_some() {
                return None;
            }
        }
        Some(object)
    }

    pub(super) fn bind_helpers(&mut self) {
        let mut patterns = Vec::new();
        for &node in &self.s.nodes {
            if node.kind() != "lexical_declaration"
                || field(node, "kind").is_none_or(|k| k.kind() != "const")
            {
                continue;
            }
            let Some(scope) = node.parent().filter(|n| n.kind() == "statement_block") else {
                continue;
            };
            for decl in children(node) {
                let (Some(name), Some(value)) =
                    (field(decl, "name"), field(decl, "value").and_then(unwrap))
                else {
                    continue;
                };
                if name.kind() == "identifier" && function(value) {
                    self.locals.insert((scope.id(), self.s.value(name)), value);
                } else if matches!(name.kind(), "identifier" | "object_pattern")
                    && value.kind() == "call_expression"
                {
                    patterns.push((scope.id(), name, value));
                }
            }
        }
        // Build the return map once per factory, even in a suite with many cases.
        let mut cache = BTreeMap::new();
        for (scope, pattern, call) in patterns {
            let Some(factory) = self.s.callee(call).and_then(|name| self.helper(name, call)) else {
                continue;
            };
            let Some((value, members)) = cache.entry(factory.id()).or_insert_with(|| {
                let value = return_value(factory)?;
                Some((value, self.members(value)))
            }) else {
                continue;
            };
            if pattern.kind() == "identifier" {
                if function(*value) {
                    self.locals.insert((scope, self.s.value(pattern)), *value);
                }
                continue;
            }
            let Some(members) = members else { continue };
            for member in children(pattern) {
                let (key, local) = match member.kind() {
                    "shorthand_property_identifier_pattern" => (member, member),
                    "pair_pattern" => {
                        let (Some(key), Some(local)) =
                            (field(member, "key"), field(member, "value"))
                        else {
                            continue;
                        };
                        if key.kind() != "property_identifier" || local.kind() != "identifier" {
                            continue;
                        }
                        (key, local)
                    }
                    _ => continue,
                };
                let Some(&value) = members.get(self.s.value(key)) else {
                    continue;
                };
                let target = match value.kind() {
                    "identifier" | "shorthand_property_identifier" => {
                        self.helper(self.s.value(value), value)
                    }
                    _ => function(value).then_some(value),
                };
                if let Some(target) = target {
                    self.locals.insert((scope, self.s.value(local)), target);
                }
            }
        }
    }
}
