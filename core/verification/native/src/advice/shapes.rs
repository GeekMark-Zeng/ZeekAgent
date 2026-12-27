//! Trace the shape of decoded values, not their contents. Only resolved local
//! positional calls participate. A name match alone cannot identify a method.
use super::probes::decoded;
use crate::cli::name;
use rustpython_ast::{self as ast, Expr, Ranged, Stmt};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

const MAX_EDGES: usize = 512;
const MAX_ARGUMENTS: usize = 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
enum Origin {
    Decoded,
    Parameter(usize, usize),
}

enum Local {
    Input(Origin),
    Instance(String),
    Internal,
    Other,
}

#[derive(Default)]
pub(super) struct Bindings {
    names: BTreeMap<String, Local>,
    maps: BTreeSet<String>,
}

pub(super) struct Assignment(String, Local);

impl Bindings {
    pub fn function(offset: usize, args: &ast::Arguments) -> Self {
        let mut bindings = Self::default();
        for (i, a) in args.posonlyargs.iter().chain(&args.args).enumerate() {
            let origin = if i < MAX_ARGUMENTS {
                Local::Input(Origin::Parameter(offset, i))
            } else {
                Local::Other
            };
            bindings.names.insert(a.def.arg.to_string(), origin);
        }
        for arg in &args.kwonlyargs {
            bindings.store(arg.def.arg.as_str());
        }
        for arg in args.vararg.iter().chain(&args.kwarg) {
            bindings.store(arg.arg.as_str());
        }
        bindings
    }

    fn source(&self, value: &Expr) -> Option<Origin> {
        match value {
            _ if decoded(value) && !self.names.contains_key("json") => Some(Origin::Decoded),
            Expr::Name(id) => match self.names.get(id.id.as_str()) {
                Some(Local::Input(origin)) => Some(*origin),
                _ => None,
            },
            Expr::Subscript(sub) => self.source(&sub.value),
            Expr::Call(call) => match &*call.func {
                Expr::Attribute(method) if method.attr.as_str() == "get" => {
                    self.source(&method.value)
                }
                _ => None,
            },
            _ => None,
        }
    }

    // Avoid proposing user input for a constant origin or an elapsed-time display.
    pub fn internal(&self, value: &Expr) -> bool {
        match value {
            Expr::Constant(_) => true,
            Expr::Name(n) => matches!(self.names.get(n.id.as_str()), Some(Local::Internal)),
            Expr::BinOp(v) => self.internal(&v.left) && self.internal(&v.right),
            Expr::Call(c) => self.internal_call(c),
            _ => false,
        }
    }

    pub fn internal_call(&self, call: &ast::ExprCall) -> bool {
        if !call.keywords.is_empty() {
            return false;
        }
        let method = match &*call.func {
            Expr::Attribute(a) => a.attr.as_str(),
            other => name(other).unwrap_or_default(),
        };
        match method {
            "perf_counter" | "perf_counter_ns" | "monotonic" | "monotonic_ns" | "process_time"
            | "process_time_ns" => call.args.is_empty(),
            "date" | "datetime" => {
                call.args.len() >= 3 && call.args.iter().all(|v| self.internal(v))
            }
            "fromisoformat" | "strptime" => call.args.first().is_some_and(|v| self.internal(v)),
            _ => false,
        }
    }

    fn binding(&self, target: &Expr, value: &Expr) -> Option<Assignment> {
        let key = name(target)?;
        let local = if self.internal(value) {
            Local::Internal
        } else if let Some(origin) = self.source(value) {
            Local::Input(origin)
        } else if let Expr::Call(call) = value
            && let Some(class) = name(&call.func)
            && class.len() <= 128
            && !self.names.contains_key(class)
        {
            Local::Instance(class.to_owned())
        } else {
            return None;
        };
        Some(Assignment(key.to_owned(), local))
    }

    // Capture the old bindings before any assignment targets are visited.
    pub fn assignments(&self, targets: &[Expr], value: &Expr) -> Vec<Assignment> {
        let mut updates = vec![];
        for target in targets {
            if let (Expr::Tuple(left), Expr::Tuple(right)) = (target, value)
                && left.elts.len() == right.elts.len()
            {
                updates.extend(
                    left.elts
                        .iter()
                        .zip(&right.elts)
                        .filter_map(|(k, v)| self.binding(k, v)),
                );
            } else if let Some(update) = self.binding(target, value) {
                updates.push(update);
            }
        }
        updates
    }

    pub fn iteration(&self, target: &Expr, values: &Expr) -> Option<Assignment> {
        let (element, values) = if let Expr::Call(call) = values
            && name(&call.func) == Some("enumerate")
            && !self.names.contains_key("enumerate")
            && let Some(sequence) = call.args.first()
            && let Expr::Tuple(tuple) = target
            && let [_, element] = tuple.elts.as_slice()
        {
            (element, sequence)
        } else {
            (target, values)
        };
        Some(Assignment(
            name(element)?.into(),
            Local::Input(self.source(values)?),
        ))
    }

    pub fn store(&mut self, key: &str) {
        self.maps.remove(key);
        self.names.insert(key.to_owned(), Local::Other);
    }

    pub fn apply(&mut self, updates: impl IntoIterator<Item = Assignment>) {
        for Assignment(key, value) in updates {
            self.names.insert(key, value);
        }
    }

    pub fn known_map(&mut self, id: &str) {
        self.maps.insert(id.to_owned());
    }
}

#[derive(Default)]
pub(super) struct Flow {
    definitions: BTreeMap<(String, String), Option<usize>>,
    receivers: BTreeMap<usize, String>,
    edges: Vec<(Origin, Origin)>,
    accesses: Vec<(Origin, usize)>,
}

impl Flow {
    pub fn index(suite: &[Stmt]) -> Self {
        let mut flow = Self::default();
        for statement in suite {
            if let Stmt::ClassDef(c) = statement {
                if !c.decorator_list.is_empty() {
                    continue;
                }
                for item in &c.body {
                    flow.define(c.name.as_str(), item);
                }
            } else {
                flow.define("", statement);
            }
        }
        for ((class, _), target) in &flow.definitions {
            if !class.is_empty()
                && let Some(offset) = target
            {
                flow.receivers.insert(*offset, class.clone());
            }
        }
        flow
    }

    // Python binds the first positional parameter of a plain instance method.
    // Its local name need not be "self", and a later store invalidates it.
    pub fn bindings(&self, offset: usize, args: &ast::Arguments) -> Bindings {
        let mut bindings = Bindings::function(offset, args);
        if let Some(class) = self.receivers.get(&offset)
            && let Some(first) = args.posonlyargs.iter().chain(&args.args).next()
        {
            bindings
                .names
                .insert(first.def.arg.to_string(), Local::Instance(class.clone()));
        }
        bindings
    }

    fn define(&mut self, class: &str, node: &Stmt) {
        let Stmt::FunctionDef(f) = node else { return };
        if class.len() > 128 || f.name.len() > 128 {
            return;
        }
        let key = (class.to_owned(), f.name.to_string());
        let value = f.decorator_list.is_empty().then(|| usize::from(f.start()));
        self.definitions
            .entry(key)
            .and_modify(|old| *old = None)
            .or_insert(value);
    }

    pub fn call(&mut self, scope: &Bindings, call: &ast::ExprCall, line: usize, caught: bool) {
        let (class, method, skip) = match &*call.func {
            Expr::Name(f) if !scope.names.contains_key(f.id.as_str()) => ("", f.id.as_str(), 0),
            Expr::Attribute(a) => {
                let method = a.attr.as_str();
                let owner = name(&a.value);
                if !caught
                    && self.accesses.len() < MAX_EDGES
                    && matches!(
                        method,
                        "get" | "items" | "keys" | "values" | "setdefault" | "update"
                    )
                    && !owner.is_some_and(|v| scope.maps.contains(v))
                    && let Some(origin) = scope.source(&a.value)
                {
                    self.accesses.push((origin, line));
                }
                let Some(Local::Instance(class)) = owner.and_then(|v| scope.names.get(v)) else {
                    return;
                };
                (class.as_str(), method, 1)
            }
            _ => return,
        };
        if method.len() > 128 || self.edges.len() >= MAX_EDGES {
            return;
        }
        let Some(Some(callee)) = self.definitions.get(&(class.into(), method.into())) else {
            return;
        };
        for (i, arg) in call.args.iter().enumerate().take(MAX_ARGUMENTS - skip) {
            if matches!(arg, Expr::Starred(_)) || self.edges.len() >= MAX_EDGES {
                break;
            }
            if let Some(origin) = scope.source(arg) {
                self.edges
                    .push((origin, Origin::Parameter(*callee, i + skip)));
            }
        }
    }

    pub fn first_access(self) -> Option<usize> {
        if self.accesses.is_empty() {
            return None;
        }
        let mut reached = BTreeSet::from([Origin::Decoded]);
        let mut queue = VecDeque::from([Origin::Decoded]);
        let mut outgoing = BTreeMap::<Origin, Vec<Origin>>::new();
        for (from, to) in self.edges {
            outgoing.entry(from).or_default().push(to);
        }
        while let Some(id) = queue.pop_front() {
            for next in outgoing.remove(&id).unwrap_or_default() {
                if reached.insert(next) {
                    queue.push_back(next);
                }
            }
        }
        self.accesses
            .into_iter()
            .filter(|(from, _)| reached.contains(from))
            .map(|(_, line)| line)
            .min()
    }
}
