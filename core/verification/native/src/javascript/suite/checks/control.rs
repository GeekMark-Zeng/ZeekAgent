//! Lower bounds only. A branch which may not run cannot add a check by
//! itself. A possible early return ends the guaranteed prefix of this call.
use super::{Context, Flow, Node, children, field, only, unwrap};

#[derive(Clone, Copy, Default, Eq, PartialEq)]
pub(super) enum Edge {
    #[default]
    Next,
    Return,
    LoopExit,
    Throw,
}

impl Flow {
    fn branch(&self) -> Self {
        // Keep scalar facts. A change inside one branch can invalidate a
        // named local, so avoid cloning or joining unbounded local maps.
        Self {
            checks: self.checks,
            launches: self.launches,
            rejected: self.rejected,
            status_required: self.status_required,
            ..Default::default()
        }
    }

    fn intersect(&mut self, other: Self) {
        if self.edge == Edge::Throw {
            *self = other;
            return;
        }
        if other.edge == Edge::Throw {
            return;
        }
        self.checks.checked &= other.checks.checked;
        self.checks.transition &= other.checks.transition;
        self.checks.launches = self.checks.launches.min(other.checks.launches);
        self.checks.clocks = self.checks.clocks.min(other.checks.clocks);
        self.launches = self.launches.min(other.launches);
        self.rejected &= other.rejected;
        self.status_required &= other.status_required;
        self.outputs.clear();
        self.edge = match (self.edge, other.edge) {
            (Edge::Return, _) | (_, Edge::Return) => Edge::Return,
            (Edge::LoopExit, _) | (_, Edge::LoopExit) => Edge::LoopExit,
            _ => Edge::Next,
        };
    }
}

impl<'a> Context<'a, '_> {
    fn number(&self, value: Node<'a>) -> Option<f64> {
        let node = unwrap(value)?;
        if node.kind() != "number" {
            return None;
        }
        let value = self.s.value(node).parse::<f64>().ok()?;
        value.is_finite().then_some(value)
    }

    fn truth(&self, value: Node<'a>, initial: Option<(&str, f64)>) -> Option<bool> {
        let value = unwrap(value)?;
        match value.kind() {
            "true" | "array" | "object" => Some(true),
            "false" | "null" => Some(false),
            "number" => Some(self.number(value)? != 0.0),
            "string" | "template_string" => Some(!self.s.string(value)?.is_empty()),
            "unary_expression" => match field(value, "operator")?.kind() {
                "!" => Some(!self.truth(field(value, "argument")?, initial)?),
                "void" => Some(false),
                _ => None,
            },
            "binary_expression" => {
                let operand = |key: &str| {
                    let node = unwrap(field(value, key)?)?;
                    if node.kind() == "identifier" {
                        let (name, n) = initial?;
                        (self.s.value(node) == name).then_some(n)
                    } else {
                        self.number(node)
                    }
                };
                let (left, right) = (operand("left")?, operand("right")?);
                Some(match field(value, "operator")?.kind() {
                    "==" | "===" => left == right,
                    "!=" | "!==" => left != right,
                    "<" => left < right,
                    "<=" => left <= right,
                    ">" => left > right,
                    ">=" => left >= right,
                    _ => return None,
                })
            }
            _ => None,
        }
    }

    pub(super) fn conditional(&mut self, node: Node<'a>, flow: &mut Flow, depth: u8) {
        let yes = field(node, "consequence");
        let no = field(node, "alternative").and_then(only);
        match field(node, "condition").and_then(|n| self.truth(n, None)) {
            Some(outcome) => {
                if let Some(branch) = if outcome { yes } else { no } {
                    self.scan(branch, flow, depth);
                }
            }
            None => {
                let mut otherwise = flow.branch();
                if let Some(branch) = yes {
                    self.scan(branch, flow, depth);
                }
                if let Some(branch) = no {
                    self.scan(branch, &mut otherwise, depth);
                }
                flow.intersect(otherwise);
            }
        }
    }

    // Switch fall-through is not an assertion source. A case may still
    // leave this function. Nested callbacks have their own return targets.
    pub(super) fn switch_exit(&mut self, node: Node<'a>, flow: &mut Flow) {
        if self.fuel == 0 || flow.edge == Edge::Return {
            return;
        }
        self.fuel -= 1;
        match node.kind() {
            "return_statement" => flow.edge = Edge::Return,
            "continue_statement" => flow.edge = Edge::LoopExit,
            "function_declaration"
            | "function_expression"
            | "generator_function"
            | "generator_function_declaration"
            | "arrow_function"
            | "method_definition" => (),
            _ => {
                for child in children(node) {
                    self.switch_exit(child, flow);
                }
            }
        }
    }

    // A directly preceding, single const binding can identify a collection.
    // Do not infer its second iteration if any other use could mutate it.
    fn iterable(&self, node: Node<'a>) -> Option<(Node<'a>, u8)> {
        let rhs = unwrap(field(node, "right")?)?;
        if rhs.kind() != "identifier" {
            return Some((rhs, 2));
        }
        let declaration = node.prev_named_sibling()?;
        let binding = only(declaration)?;
        let name = self.s.value(rhs);
        if declaration.kind() != "lexical_declaration"
            || field(declaration, "kind")?.kind() != "const"
            || self.s.value(field(binding, "name")?) != name
        {
            return None;
        }
        let cap = if self.uses.get(name) == Some(&2) {
            2
        } else {
            1
        };
        Some((unwrap(field(binding, "value")?)?, cap))
    }

    // Count only ordinary array elements. Cap work at the restart threshold.
    fn iterations(&self, node: Node<'a>) -> Option<u8> {
        match node.kind() {
            "do_statement" => Some(1),
            "for_in_statement" => {
                let (rhs, cap) = self.iterable(node)?;
                let op = field(node, "operator")?.kind();
                match rhs.kind() {
                    "array" if op == "of" => {
                        let mut fixed = 0;
                        for item in children(rhs) {
                            if item.kind() == "spread_element" {
                                return None;
                            }
                            fixed += 1;
                            if fixed == cap {
                                break;
                            }
                        }
                        Some(fixed)
                    }
                    "string" if self.s.string(rhs)?.is_empty() => Some(0),
                    "object" | "array" if op == "in" && children(rhs).next().is_none() => Some(0),
                    _ => None,
                }
            }
            _ => {
                let initial = field(node, "initializer")
                    .and_then(only)
                    .and_then(|binding| {
                        if binding.kind() != "variable_declarator" {
                            return None;
                        }
                        let var = field(binding, "name")?;
                        if var.kind() != "identifier" {
                            return None;
                        }
                        Some((self.s.value(var), self.number(field(binding, "value")?)?))
                    });
                Some(u8::from(self.truth(field(node, "condition")?, initial)?))
            }
        }
    }

    pub(super) fn loop_body(&mut self, node: Node<'a>, flow: &mut Flow, depth: u8) {
        let Some(body) = field(node, "body") else {
            return;
        };
        match self.iterations(node) {
            Some(iterations) => {
                for _ in 0..iterations {
                    self.scan(body, flow, depth);
                    if flow.edge != Edge::Next {
                        break;
                    }
                }
            }
            None => {
                let skipped = flow.branch();
                self.scan(body, flow, depth);
                flow.intersect(skipped);
            }
        }
        if flow.edge == Edge::LoopExit {
            flow.edge = Edge::Next;
        }
    }

    pub(super) fn protected(&mut self, node: Node<'a>, flow: &mut Flow, depth: u8) {
        let mut handler = flow.branch();
        if let Some(body) = field(node, "body") {
            self.scan(body, flow, depth);
        }
        if let Some(caught) = field(node, "handler").and_then(|h| field(h, "body")) {
            self.scan(caught, &mut handler, depth);
            flow.intersect(handler);
        }
        if let Some(cleanup) = field(node, "finalizer").and_then(|h| field(h, "body")) {
            let exit = std::mem::take(&mut flow.edge);
            self.scan(cleanup, flow, depth);
            if flow.edge == Edge::Next {
                flow.edge = exit;
            }
        }
    }
}
