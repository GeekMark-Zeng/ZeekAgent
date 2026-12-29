//! Source-only inspection. No project code or external executable runs here.
//! Reject ambiguous syntax and bound both recovery in the parser and walks.
use std::ops::ControlFlow;
use tree_sitter::{Node, ParseOptions, Parser};

mod advice;
pub use advice::javascript_probes;
mod measurement;
mod suite;
pub(super) use measurement::recorded;
pub(super) use suite::methods;

pub(super) fn script(path: &str) -> bool {
    matches!(path.rsplit_once('.'), Some((_, "js" | "cjs" | "mjs")))
}

/// Count only a direct observation in the returned expression of a page
/// probe. Comments, quoted selectors and earlier discarded reads do not count.
pub(super) fn observes_document(function: &str) -> bool {
    if function.len() > 16 * 1024 || !function.contains("document") {
        return false;
    }
    parse(&format!("({function})"), |s| {
        let expression = only(s.nodes[0])?;
        let probe = unwrap(only(expression)?)?;
        if !matches!(probe.kind(), "arrow_function" | "function_expression")
            || children(field(probe, "parameters")?).next().is_some()
            || field(probe, "name").is_some()
        {
            return None;
        }
        let mut body = field(probe, "body")?;
        if body.kind() == "statement_block" {
            let statement = only(body)?;
            if statement.kind() != "return_statement" {
                return None;
            }
            body = only(statement)?;
        }
        let mut read = false;
        for node in s
            .nodes
            .iter()
            .filter(|n| body.start_byte() <= n.start_byte() && n.end_byte() <= body.end_byte())
        {
            match node.kind() {
                "function_expression"
                | "arrow_function"
                | "sequence_expression"
                | "assignment_expression"
                | "augmented_assignment_expression"
                | "update_expression" => return None,
                "member_expression" | "subscript_expression" => {
                    let object = field(*node, "object")?;
                    read |= object.kind() == "identifier" && s.value(object) == "document";
                }
                _ => {}
            }
        }
        read.then_some(())
    })
    .is_some()
}

pub(super) fn parse<T>(text: &str, inspect: impl FnOnce(Source<'_>) -> Option<T>) -> Option<T> {
    if text.len() > 256 * 1024 || text.contains('\0') {
        return None;
    }
    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_javascript::LANGUAGE.into())
        .ok()?;
    let mut fuel = 4096_u32;
    let mut check = |_: &tree_sitter::ParseState| {
        if fuel == 0 {
            return ControlFlow::Break(());
        }
        fuel -= 1;
        ControlFlow::Continue(())
    };
    let bytes = text.as_bytes();
    let tree = parser.parse_with_options(
        &mut |offset, _| bytes.get(offset..).unwrap_or_default(),
        None,
        Some(ParseOptions::new().progress_callback(&mut check)),
    )?;
    let root = tree.root_node();
    if root.has_error() || root.descendant_count() > 32_768 {
        return None;
    }
    let mut pending = vec![(root, 0)];
    let mut nodes = Vec::new();
    while let Some((node, depth)) = pending.pop() {
        if depth > 64 || node.is_missing() {
            return None;
        }
        nodes.push(node);
        pending.extend(children(node).rev().map(|n| (n, depth + 1)));
    }
    inspect(Source { text, nodes })
}

pub(super) struct Source<'a> {
    text: &'a str,
    nodes: Vec<Node<'a>>,
}

fn children(node: Node<'_>) -> impl DoubleEndedIterator<Item = Node<'_>> {
    // Iterate siblings with a cursor. Repeated indexing is quadratic on
    // large arrays and statement lists.
    let mut cursor = node.walk();
    node.named_children(&mut cursor)
        .filter(|n| !n.is_extra())
        .collect::<Vec<_>>()
        .into_iter()
}

fn only(node: Node<'_>) -> Option<Node<'_>> {
    let mut children = children(node);
    let first = children.next()?;
    children.next().is_none().then_some(first)
}

fn field<'a>(node: Node<'a>, key: &str) -> Option<Node<'a>> {
    node.child_by_field_name(key)
}

fn unwrap(mut node: Node<'_>) -> Option<Node<'_>> {
    while node.kind() == "parenthesized_expression" {
        node = only(node)?;
    }
    Some(node)
}

impl<'a> Source<'a> {
    fn value(&self, node: Node<'a>) -> &'a str {
        self.text.get(node.byte_range()).unwrap_or("")
    }

    fn string(&self, node: Node<'a>) -> Option<&'a str> {
        let value = self.value(node);
        if !matches!(node.kind(), "string" | "template_string")
            || value.len() < 2
            || value.contains('\\')
            || value.contains("\u{2028}")
            || node.kind() == "template_string" && value.contains("${")
        {
            return None;
        }
        value.get(1..value.len() - 1)
    }

    fn callee(&self, node: Node<'a>) -> Option<&'a str> {
        if node.kind() != "call_expression" || field(node, "optional_chain").is_some() {
            return None;
        }
        Some(self.value(field(node, "function")?))
    }

    fn module(&self, node: Node<'a>) -> Option<&'a str> {
        match node.kind() {
            "import_statement" => self.string(field(node, "source")?),
            "call_expression" if self.callee(node) == Some("require") => {
                self.string(only(field(node, "arguments")?)?)
            }
            _ => None,
        }
    }
}
