//! Resolve a small, non-executing subset of Python unittest launch shapes.
//! Static reachability is an upper bound. The process journal supplies the
//! independent lower bound, and a command prefix cannot be obtained by eval.
use rustpython_ast::{
    self as ast, Constant, Expr, ExprContext, Operator, Stmt, StmtFunctionDef as Function, Visitor,
};
use rustpython_parser::{Mode, Parse, Tok, lexer};
use std::collections::{BTreeMap, BTreeSet};

pub(super) fn name(expr: &Expr) -> Option<&str> {
    if let Expr::Name(id) = expr {
        Some(id.id.as_str())
    } else {
        None
    }
}

pub(super) fn literal(expr: &Expr) -> Option<&str> {
    if let Expr::Constant(value) = expr
        && let Constant::Str(text) = &value.value
    {
        Some(text)
    } else {
        None
    }
}

fn attribute<'a>(expr: &'a Expr, owner: &str) -> Option<&'a str> {
    if let Expr::Attribute(field) = expr
        && name(&field.value) == Some(owner)
    {
        Some(field.attr.as_str())
    } else {
        None
    }
}

fn elements(expr: &Expr) -> Option<&[Expr]> {
    match expr {
        Expr::List(list) => Some(&list.elts),
        Expr::Tuple(tuple) => Some(&tuple.elts),
        _ => None,
    }
}

// These are inspection limits. Declining a document never executes it,
// truncates it to a prefix or treats missing evidence as successful.
const MAX_TOKENS: usize = 32_768;
const MAX_LINE_TOKENS: usize = 384;
const MAX_NESTING: usize = 48;
const MAX_OPERATORS: usize = 64;
const MAX_DIGITS: usize = 4096;

// RustPython constructs arbitrary precision integers inside the lexer, before
// callers see the token. Guard unusually long digit sequences up front, also
// inside replacement fields. Numeric separators do not reset the counter.
fn bounded_numbers(source: &str) -> bool {
    let mut bytes = source.bytes().peekable();
    while let Some(first) = bytes.next() {
        if !first.is_ascii_digit() {
            continue;
        }
        let hex = first == b'0' && bytes.next_if(|b| matches!(b, b'x' | b'X')).is_some();
        let mut digits = 1;
        while let Some(b) =
            bytes.next_if(|b| *b == b'_' || b.is_ascii_digit() || hex && b.is_ascii_hexdigit())
        {
            digits += usize::from(b != b'_');
            if digits > MAX_DIGITS {
                return false;
            }
        }
    }
    true
}

// An f-string is one token. RustPython parses its fields separately, including
// nested formatting expressions. Count possible recursive operators throughout
// the field span without evaluating escapes or implementing a second parser.
#[derive(Default)]
struct FieldCost {
    tokens: usize,
    operators: usize,
    openings: usize,
}

fn formatted_cost(token: &Tok) -> FieldCost {
    let mut cost = FieldCost::default();
    let Tok::String { value, kind, .. } = token else {
        return cost;
    };
    if !kind.is_any_fstring() {
        return cost;
    }
    let Some((_, tail)) = value.split_once('{') else {
        return cost;
    };
    let fields = tail.rsplit_once('}').map_or(tail, |(body, _)| body);
    cost.openings = 1;
    cost.operators = 2;
    let word = |c: char| c.is_alphanumeric() || c == '_';
    for name in fields.split(|c| !word(c)).filter(|s| !s.is_empty()) {
        cost.tokens += 1;
        if matches!(name, "if" | "lambda" | "not" | "await" | "yield" | "for") {
            cost.operators += 1;
        }
    }
    for c in fields.chars().filter(|&c| !c.is_whitespace() && !word(c)) {
        cost.tokens += 1;
        cost.openings += usize::from("([{".contains(c));
        cost.operators += usize::from("([{.+-~*/%@&|^:<>=!".contains(c));
    }
    cost
}

pub(super) fn parse(text: &str) -> Option<ast::Suite> {
    if text.len() > 256 * 1024 || text.contains('\0') || !bounded_numbers(text) {
        return None;
    }
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    let tokens = bounded_tokens(lexer::lex(text, Mode::Module))?;
    ast::Suite::parse_tokens(tokens, "<sealed test>").ok()
}

#[cfg(test)]
mod source_limits;

#[cfg(test)]
pub(crate) mod fixtures;

#[cfg(test)]
mod observations;

fn bounded_tokens(input: impl Iterator<Item = lexer::LexResult>) -> Option<Vec<lexer::LexResult>> {
    let mut tokens = Vec::new();
    let mut remaining = MAX_TOKENS;
    let (mut line, mut operators, mut brackets) = (0, 0, 0usize);
    // RustPython lowers elif to an If inside the previous else suite.
    // Keep the active chain at each indentation and reset on a new statement.
    let mut chains = [0usize; MAX_NESTING + 1];
    let (mut indent, mut branches) = (0usize, 0);
    for token in input {
        let item = token.ok()?;
        let fields = formatted_cost(&item.0);
        remaining = remaining.checked_sub(1 + fields.tokens)?;
        match &item.0 {
            Tok::Newline => {
                line = 0;
                operators = 0;
            }
            Tok::Indent => {
                indent += 1;
                *chains.get_mut(indent)? = 0;
            }
            Tok::Dedent => {
                branches -= chains[indent];
                indent = indent.checked_sub(1)?;
            }
            tok => {
                if line == 0 {
                    match tok {
                        Tok::Elif => {
                            chains[indent] += 1;
                            branches += 1;
                        }
                        Tok::Else => {}
                        _ => {
                            branches -= chains[indent];
                            chains[indent] = 0;
                        }
                    }
                }
                line += 1 + fields.tokens;
                operators += fields.operators;
                // Calls, lookups and binary expressions can form a deep tree
                // even if only one pair of delimiters is open at a time.
                match tok {
                    Tok::Lpar | Tok::Lsqb | Tok::Lbrace => {
                        brackets += 1;
                        operators += 1;
                    }
                    Tok::Rpar | Tok::Rsqb | Tok::Rbrace => brackets = brackets.checked_sub(1)?,
                    Tok::Dot
                    | Tok::Plus
                    | Tok::Minus
                    | Tok::Star
                    | Tok::DoubleStar
                    | Tok::At
                    | Tok::Slash
                    | Tok::DoubleSlash
                    | Tok::Percent
                    | Tok::Tilde
                    | Tok::LeftShift
                    | Tok::RightShift
                    | Tok::Vbar
                    | Tok::Amper
                    | Tok::CircumFlex
                    | Tok::ColonEqual
                    | Tok::If
                    | Tok::Lambda
                    | Tok::Not
                    | Tok::Await
                    | Tok::Yield
                    | Tok::For => operators += 1,
                    _ => {}
                }
            }
        }
        let scope = indent + branches;
        if line > MAX_LINE_TOKENS
            || scope + brackets + fields.openings > MAX_NESTING
            || scope + operators > MAX_OPERATORS
        {
            return None;
        }
        tokens.push(Ok(item));
    }
    Some(tokens)
}

#[derive(Default)]
struct Use {
    writes: BTreeMap<String, usize>,
    reads: BTreeMap<String, usize>,
    fields: BTreeSet<String>,
    dynamic: bool,
    returns: bool,
}

impl Use {
    fn inspect(stmt: &Stmt) -> Self {
        let mut out = Self::default();
        out.visit_stmt(stmt.clone());
        out
    }
    fn suite(body: &[Stmt]) -> Self {
        let mut out = Self::default();
        for stmt in body {
            out.visit_stmt(stmt.clone());
        }
        out
    }
    fn loads(&self, name: &str) -> usize {
        *self.reads.get(name).unwrap_or(&0)
    }
    fn changes(&self, name: &str) -> usize {
        *self.writes.get(name).unwrap_or(&0)
    }
    fn count(&self, name: &str) -> usize {
        self.loads(name) + self.changes(name)
    }
    fn assign(&mut self, label: &str) {
        *self.writes.entry(label.into()).or_default() += 1;
    }
}

impl Visitor for Use {
    fn visit_expr_name(&mut self, n: ast::ExprName) {
        if n.ctx == ExprContext::Load {
            *self.reads.entry(n.id.to_string()).or_default() += 1;
        } else {
            self.assign(n.id.as_str());
        }
    }
    fn visit_expr_attribute(&mut self, n: ast::ExprAttribute) {
        if n.ctx != ExprContext::Load {
            self.fields.insert(n.attr.to_string());
            if matches!(
                name(&n.value),
                Some("subprocess" | "sys" | "unittest" | "tempfile")
            ) {
                self.dynamic = true;
            }
        }
        if matches!(
            n.attr.as_str(),
            "__dict__" | "__globals__" | "__subclasses__"
        ) {
            self.dynamic = true;
        }
        self.generic_visit_expr_attribute(n);
    }
    fn visit_expr_call(&mut self, n: ast::ExprCall) {
        if matches!(
            name(&n.func),
            Some(
                "vars"
                    | "locals"
                    | "globals"
                    | "setattr"
                    | "delattr"
                    | "eval"
                    | "exec"
                    | "__import__"
            )
        ) {
            self.dynamic = true;
        }
        self.generic_visit_expr_call(n);
    }
    fn visit_alias(&mut self, n: ast::Alias) {
        if matches!(n.name.as_str(), "mock" | "unittest.mock" | "*") {
            self.dynamic = true;
        }
        // A dotted import without an alias binds its first component.
        let module = n.name.as_str();
        let bound = module.split_once('.').map_or(module, |(first, _)| first);
        self.assign(n.asname.as_ref().map_or(bound, |name| name.as_str()));
    }
    fn visit_stmt_import_from(&mut self, n: ast::StmtImportFrom) {
        if n.module
            .as_ref()
            .is_some_and(|m| matches!(m.as_str(), "mock" | "unittest.mock"))
        {
            self.dynamic = true;
        }
        self.generic_visit_stmt_import_from(n);
    }
    fn visit_stmt_function_def(&mut self, n: Function) {
        self.assign(n.name.as_str());
        self.generic_visit_stmt_function_def(n);
    }
    fn visit_stmt_async_function_def(&mut self, n: ast::StmtAsyncFunctionDef) {
        self.assign(n.name.as_str());
        self.generic_visit_stmt_async_function_def(n);
    }
    fn visit_excepthandler_except_handler(&mut self, n: ast::ExceptHandlerExceptHandler) {
        if let Some(name) = &n.name {
            self.assign(name.as_str());
        }
        self.generic_visit_excepthandler_except_handler(n);
    }
    fn visit_match_case(&mut self, n: ast::MatchCase) {
        self.visit_pattern(n.pattern);
        if let Some(expr) = n.guard {
            self.visit_expr(*expr);
        }
        for stmt in n.body {
            self.visit_stmt(stmt);
        }
    }
    fn visit_pattern(&mut self, n: ast::Pattern) {
        let bound = match &n {
            ast::Pattern::MatchAs(p) => &p.name,
            ast::Pattern::MatchStar(p) => &p.name,
            ast::Pattern::MatchMapping(p) => &p.rest,
            _ => &None,
        };
        if let Some(name) = bound {
            self.assign(name.as_str());
        }
        self.generic_visit_pattern(n);
    }
    fn visit_stmt_class_def(&mut self, n: ast::StmtClassDef) {
        self.assign(n.name.as_str());
        self.generic_visit_stmt_class_def(n);
    }
    fn visit_keyword(&mut self, n: ast::Keyword) {
        self.visit_expr(n.value);
    }
    fn visit_arguments(&mut self, args: ast::Arguments) {
        for arg in args
            .posonlyargs
            .into_iter()
            .chain(args.args)
            .chain(args.kwonlyargs)
        {
            self.assign(arg.def.arg.as_str());
            if let Some(expr) = arg.default {
                self.visit_expr(*expr);
            }
        }
        for arg in args.kwarg.into_iter().chain(args.vararg) {
            self.assign(arg.arg.as_str());
        }
    }
    fn visit_withitem(&mut self, n: ast::WithItem) {
        self.visit_expr(n.context_expr);
        if let Some(var) = n.optional_vars {
            self.visit_expr(*var);
        }
    }
    fn visit_stmt_return(&mut self, n: ast::StmtReturn) {
        self.returns = true;
        self.generic_visit_stmt_return(n);
    }
    fn visit_expr_named_expr(&mut self, _: ast::ExprNamedExpr) {
        self.dynamic = true;
    }
    fn visit_stmt_nonlocal(&mut self, _: ast::StmtNonlocal) {
        self.dynamic = true;
    }
    fn visit_stmt_global(&mut self, _: ast::StmtGlobal) {
        self.dynamic = true;
    }
}

#[derive(Default)]
struct Calls(Vec<ast::ExprCall>);
impl Visitor for Calls {
    fn visit_expr(&mut self, n: Expr) {
        match n {
            Expr::Lambda(_)
            | Expr::IfExp(_)
            | Expr::BoolOp(_)
            | Expr::ListComp(_)
            | Expr::SetComp(_)
            | Expr::DictComp(_)
            | Expr::GeneratorExp(_) => {}
            _ => self.generic_visit_expr(n),
        }
    }
    fn visit_expr_call(&mut self, n: ast::ExprCall) {
        self.0.push(n.clone());
        self.generic_visit_expr_call(n);
    }
    fn visit_keyword(&mut self, n: ast::Keyword) {
        self.visit_expr(n.value);
    }
}

fn parent(key: &str) -> &str {
    key.rsplit_once('/').map_or("", |(parent, _)| parent)
}
fn join(base: &str, file: &str) -> String {
    if base.is_empty() {
        file.to_owned()
    } else {
        format!("{base}/{file}")
    }
}

struct Environment<'a> {
    entry: &'a str,
    variables: BTreeMap<String, String>,
    interpreters: BTreeSet<String>,
    global: Use,
    methods: BTreeMap<String, &'a Function>,
    helpers: BTreeMap<String, &'a Function>,
    builders: BTreeSet<String>,
    native_tempfile: bool,
    has_path: bool,
}

impl Environment<'_> {
    // An indexed ancestor is meaningful only for the bound test file. Never
    // resolve a path on the host or clamp an out-of-snapshot index to root.
    fn ancestor(&self, lookup: &ast::ExprSubscript) -> Option<String> {
        let Expr::Attribute(field) = &*lookup.value else {
            return None;
        };
        if !self.has_path
            || field.attr.as_str() != "parents"
            || self.global.fields.contains("parents")
        {
            return None;
        }
        let mut base = &*field.value;
        if let Expr::Call(resolve) = base
            && let Expr::Attribute(method) = &*resolve.func
            && method.attr.as_str() == "resolve"
            && resolve.args.is_empty()
            && resolve.keywords.is_empty()
            && !self.global.fields.contains("resolve")
        {
            base = &method.value;
        }
        let Expr::Call(path) = base else {
            return None;
        };
        if name(&path.func) != Some("Path")
            || !path.keywords.is_empty()
            || !matches!(path.args.as_slice(), [arg] if name(arg) == Some("__file__"))
        {
            return None;
        }
        let Expr::Constant(c) = &*lookup.slice else {
            return None;
        };
        let Constant::Int(index) = &c.value else {
            return None;
        };
        let mut path = self.variables.get("__file__")?.as_str();
        for _ in 0..=usize::try_from(index).ok()? {
            if path.is_empty() {
                return None;
            }
            path = parent(path);
        }
        Some(path.into())
    }

    fn location(&self, expr: &Expr) -> Option<String> {
        match expr {
            Expr::Name(n) => self.variables.get(n.id.as_str()).cloned(),
            Expr::Constant(_) => literal(expr).filter(|s| crate::path(s)).map(String::from),
            Expr::Call(c) if c.keywords.is_empty() => {
                if let Expr::Attribute(m) = &*c.func {
                    let location = self.location(&m.value)?;
                    return match (m.attr.as_str(), c.args.as_slice()) {
                        ("resolve", []) => Some(location),
                        ("with_name", [arg]) => {
                            let file =
                                literal(arg).filter(|s| !s.contains('/') && crate::path(s))?;
                            Some(join(parent(&location), file))
                        }
                        _ => None,
                    };
                }
                if c.args.len() == 1
                    && (name(&c.func) == Some("str")
                        || (self.has_path && name(&c.func) == Some("Path")))
                {
                    self.location(&c.args[0])
                } else {
                    None
                }
            }
            Expr::Attribute(a) if a.attr.as_str() == "parent" => self
                .location(&a.value)
                .filter(|base| !base.is_empty())
                .map(|base| parent(&base).into()),
            Expr::Subscript(sub) => self.ancestor(sub),
            Expr::BinOp(op) if op.op == Operator::Div => {
                Some(join(&self.location(&op.left)?, &self.location(&op.right)?))
            }
            _ => None,
        }
    }

    fn interpreter(&self, expr: &Expr) -> bool {
        // A write through a module alias can replace the interpreter too.
        !self.global.fields.contains("executable")
            && (attribute(expr, "sys") == Some("executable")
                || name(expr).is_some_and(|key| self.interpreters.contains(key)))
    }

    fn prefix(&self, expr: &Expr) -> bool {
        let Some(args) = elements(expr) else {
            return false;
        };
        if args.len() < 2 || !self.interpreter(&args[0]) {
            return false;
        }
        let idx = if literal(&args[1]) == Some("-B") {
            2
        } else {
            1
        };
        args.get(idx).and_then(|arg| self.location(arg)).as_deref() == Some(self.entry)
    }

    fn permitted_tail(&self, func: &Function, statement: &Stmt, variable: &str) -> bool {
        let usage = Use::inspect(statement);
        if usage.dynamic || usage.count(variable) != 1 {
            return false;
        }
        let statement = match statement {
            Stmt::If(branch) if branch.orelse.is_empty() && branch.body.len() == 1 => {
                &branch.body[0]
            }
            Stmt::For(iter) if iter.orelse.is_empty() && iter.body.len() == 1 => {
                let Some(named) = func.args.kwarg.as_ref() else {
                    return false;
                };
                let Expr::Call(source) = &*iter.iter else {
                    return false;
                };
                let Expr::Tuple(targets) = &*iter.target else {
                    return false;
                };
                if !source.args.is_empty()
                    || !source.keywords.is_empty()
                    || attribute(&source.func, named.arg.as_str()) != Some("items")
                    || targets.elts.len() != 2
                    || targets
                        .elts
                        .iter()
                        .any(|t| name(t).is_none() || name(t) == Some(variable))
                {
                    return false;
                }
                &iter.body[0]
            }
            other => other,
        };
        match statement {
            Stmt::AugAssign(add) => {
                name(&add.target) == Some(variable)
                    && add.op == Operator::Add
                    && matches!(*add.value, Expr::List(_))
            }
            Stmt::Expr(stmt) if let Expr::Call(call) = &*stmt.value => {
                if !call.keywords.is_empty() || call.args.len() != 1 {
                    return false;
                }
                match attribute(&call.func, variable) {
                    Some("append") => !matches!(call.args[0], Expr::Starred(_)),
                    Some("extend") => elements(&call.args[0]).is_some(),
                    _ => false,
                }
            }
            _ => false,
        }
    }

    fn builder(&self, func: &Function) -> bool {
        if !func.decorator_list.is_empty() {
            return false;
        }
        let Some((Stmt::Return(last), body)) = func.body.split_last() else {
            return false;
        };
        let Some(expr) = last.value.as_deref() else {
            return false;
        };
        let left = if let Expr::BinOp(add) = expr {
            let Expr::Call(suffix) = &*add.right else {
                return false;
            };
            let Some(var) = &func.args.vararg else {
                return false;
            };
            if add.op != Operator::Add
                || name(&suffix.func) != Some("list")
                || !suffix.keywords.is_empty()
                || suffix.args.len() != 1
                || name(&suffix.args[0]) != Some(var.arg.as_str())
                || self.global.changes("list") != 0
                || Use::suite(&func.body).changes(var.arg.as_str()) != 0
                || var.arg.as_str() == "list"
            {
                return false;
            }
            &*add.left
        } else {
            expr
        };
        if body.is_empty() {
            return self.prefix(left);
        }
        let Some(argv) = name(left) else {
            return false;
        };
        let Stmt::Assign(first) = &body[0] else {
            return false;
        };
        first.targets.len() == 1
            && name(&first.targets[0]) == Some(argv)
            && self.prefix(&first.value)
            && Use::inspect(&body[0]).count(argv) == 1
            && body[1..]
                .iter()
                .all(|statement| self.permitted_tail(func, statement, argv))
    }

    fn static_launch(&self, call: &ast::ExprCall, locals: &BTreeSet<String>) -> bool {
        if !matches!(
            attribute(&call.func, "subprocess"),
            Some("run" | "Popen" | "check_call" | "check_output")
        ) || call.keywords.iter().any(|kw| {
            kw.arg
                .as_ref()
                .is_none_or(|arg| matches!(arg.as_str(), "shell" | "executable"))
        }) {
            return false;
        }
        let Some(first) = call.args.first() else {
            return false;
        };
        if let Expr::Call(builder) = first {
            return attribute(&builder.func, "self").is_some_and(|key| self.builders.contains(key));
        }
        let prefix = if let Expr::BinOp(add) = first {
            if add.op != Operator::Add || elements(&add.right).is_none() {
                return false;
            }
            &*add.left
        } else {
            first
        };
        self.prefix(prefix) || name(prefix).is_some_and(|v| locals.contains(v))
    }

    fn launches(
        &self,
        func: &Function,
        visiting: &mut BTreeSet<usize>,
        memo: &mut BTreeMap<(usize, bool), u8>,
        test: bool,
    ) -> u8 {
        let identity = usize::from(func.range.start());
        if visiting.len() >= 16 || !func.decorator_list.is_empty() {
            return 0;
        }
        if let Some(&count) = memo.get(&(identity, test)) {
            return count;
        }
        if !visiting.insert(identity) {
            return 0;
        }
        let body = direct_body(func, self.native_tempfile);
        let bindings = Use::suite(body);
        if bindings.changes("self") != 0 {
            visiting.remove(&identity);
            return 0;
        }
        let mut has_assertion = false;
        let mut launches = 0u8;
        let mut locals = BTreeSet::new();
        let mut helpers = BTreeMap::new();
        for stmt in body {
            if let Stmt::FunctionDef(inner) = stmt {
                if bindings.changes(inner.name.as_str()) == 1 {
                    helpers.insert(inner.name.to_string(), inner);
                }
                continue;
            }
            if let Stmt::Assign(assign) = stmt
                && assign.targets.len() == 1
                && self.prefix(&assign.value)
                && let Some(key) = name(&assign.targets[0])
                && Use::inspect(stmt).count(key) == 1
            {
                locals.insert(key.to_owned());
            }
            let mut calls = Calls::default();
            match stmt {
                Stmt::Assign(_) | Stmt::Expr(_) | Stmt::Return(_) | Stmt::Assert(_) => {
                    calls.visit_stmt(stmt.clone())
                }
                _ => {}
            }
            let usage = Use::inspect(stmt);
            locals.retain(|v| {
                if usage.count(v) == 0 {
                    return true;
                }
                if let Stmt::Assign(a) = stmt
                    && a.targets.len() == 1
                    && name(&a.targets[0]) == Some(v)
                    && self.prefix(&a.value)
                {
                    return true;
                }
                if self.permitted_tail(func, stmt, v) {
                    return true;
                }
                let safe =
                    calls
                        .0
                        .iter()
                        .filter(|c| {
                            self.static_launch(c,&BTreeSet::from([v.clone()]))
                    && c.args.first().is_some_and(|arg|name(arg)==Some(v) ||
                        matches!(arg,Expr::BinOp(add) if name(&add.left)==Some(v)))
                        })
                        .count();
                usage.loads(v) == safe && usage.changes(v) == 0
            });
            for call in &calls.0 {
                if self.static_launch(call, &locals) {
                    launches = launches.saturating_add(1);
                    continue;
                }
                let helper = if let Some(key) = attribute(&call.func, "self") {
                    self.methods.get(key).copied()
                } else if let Some(key) = name(&call.func) {
                    helpers
                        .get(key)
                        .copied()
                        .or_else(|| self.helpers.get(key).copied())
                } else {
                    None
                };
                if let Some(definition) = helper {
                    launches =
                        launches.saturating_add(self.launches(definition, visiting, memo, false));
                }
            }
            if launches > 0 {
                has_assertion |= matches!(stmt, Stmt::Assert(_))
                    || matches!(stmt,Stmt::Expr(e) if matches!(&*e.value,Expr::Call(c)
                        if attribute(&c.func,"self").is_some_and(|n|n.starts_with("assert"))));
            }
            if usage.returns || matches!(stmt, Stmt::Raise(_)) {
                break;
            }
        }
        visiting.remove(&identity);
        let result = if test && !has_assertion {
            0
        } else {
            launches.min(2)
        };
        memo.insert((identity, test), result);
        result
    }
}

fn direct_body(func: &Function, native_tempfile: bool) -> &[Stmt] {
    if let [Stmt::With(scope)] = func.body.as_slice()
        && native_tempfile
        && scope.items.len() == 1
        && let Expr::Call(c) = &scope.items[0].context_expr
        && attribute(&c.func, "tempfile") == Some("TemporaryDirectory")
    {
        return &scope.body;
    }
    &func.body
}

fn plain_import(suite: &[Stmt], key: &str) -> bool {
    suite.iter().any(|stmt| {
        matches!(stmt,Stmt::Import(import) if import.names.iter()
        .any(|a|a.name.as_str()==key && a.asname.is_none()))
    })
}

pub(crate) fn analyze(
    source: &str,
    file: &str,
    entry: Option<&str>,
) -> BTreeMap<(String, String), u8> {
    let Some(body) = parse(source) else {
        return BTreeMap::new();
    };
    analyze_syntax(body, file, entry)
}

fn analyze_syntax(
    body: Vec<Stmt>,
    file: &str,
    entry: Option<&str>,
) -> BTreeMap<(String, String), u8> {
    let mut output = BTreeMap::new();
    let global = Use::suite(&body);
    let native = entry.is_some()
        && !global.dynamic
        && global.changes("__file__") == 0
        && global.changes("str") == 0
        && global.changes("Path") <= 1
        && ["sys", "subprocess"]
            .iter()
            .all(|tag| plain_import(&body, tag) && global.changes(tag) == 1);
    let mut env = Environment {
        entry: entry.unwrap_or_default(),
        variables: BTreeMap::from([("__file__".into(), file.to_owned())]),
        interpreters: BTreeSet::new(),
        global,
        methods: BTreeMap::new(),
        helpers: BTreeMap::new(),
        builders: BTreeSet::new(),
        native_tempfile: plain_import(&body, "tempfile"),
        has_path: false,
    };
    let mut has_sys = false;
    for stmt in &body {
        has_sys |= plain_import(std::slice::from_ref(stmt), "sys");
        if let Stmt::ImportFrom(import) = stmt
            && import
                .level
                .as_ref()
                .is_none_or(|level| level.to_u32() == 0)
            && import
                .module
                .as_ref()
                .is_some_and(|id| id.as_str() == "pathlib")
            && import
                .names
                .iter()
                .any(|a| a.name.as_str() == "Path" && a.asname.is_none())
        {
            env.has_path = true;
        }
        if let Stmt::Assign(a) = stmt
            && a.targets.len() == 1
            && let Some(k) = name(&a.targets[0])
            && env.global.changes(k) == 1
        {
            if has_sys && env.interpreter(&a.value) {
                env.interpreters.insert(k.into());
            } else if let Some(v) = env.location(&a.value) {
                env.variables.insert(k.into(), v);
            }
        }
        if let Stmt::FunctionDef(f) = stmt
            && env.global.changes(f.name.as_str()) == 1
        {
            env.helpers.insert(f.name.to_string(), f);
        }
    }
    for stmt in &body {
        let Stmt::ClassDef(class) = stmt else {
            continue;
        };
        if env.global.changes(class.name.as_str()) != 1 || !class.decorator_list.is_empty() {
            continue;
        }
        let bindings = Use::suite(&class.body);
        env.methods.clear();
        env.builders.clear();
        for child in &class.body {
            let Stmt::FunctionDef(f) = child else {
                continue;
            };
            let key = f.name.as_str();
            if bindings.changes(key) == 1
                && !env.global.fields.contains(key)
                && f.args
                    .posonlyargs
                    .iter()
                    .chain(&f.args.args)
                    .next()
                    .is_some_and(|a| a.def.arg.as_str() == "self")
            {
                env.methods.insert(key.into(), f);
            }
        }
        for (key, func) in &env.methods {
            if native && env.builder(func) {
                env.builders.insert(key.clone());
            }
        }
        let mut memo = BTreeMap::new();
        for (key, func) in &env.methods {
            if key.starts_with("test_")
                && func
                    .body
                    .iter()
                    .take_while(|s| !matches!(s, Stmt::Return(_) | Stmt::Raise(_)))
                    .any(|s| {
                        !matches!(s, Stmt::Pass(_))
                            && !matches!(s, Stmt::Expr(e) if literal(&e.value).is_some())
                    })
            {
                let count = if native {
                    env.launches(func, &mut BTreeSet::new(), &mut memo, true)
                } else {
                    0
                };
                output.insert((class.name.to_string(), key.to_owned()), count);
            }
        }
    }
    output
}
