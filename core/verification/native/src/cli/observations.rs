//! Regressions for externally supplied project launchers. These exercise the
//! language's static resolver without embedding or executing project code.
use super::{analyze_syntax, fixtures::*};
use rustpython_ast::{
    self as ast, Constant, Expr,
    ExprContext::{Load, Store},
    Operator::{Add, Div},
    Stmt,
};

fn binding(name: &str) -> ast::Alias {
    ast::Alias {
        range: line(1),
        name: name.into(),
        asname: None,
    }
}

fn modules() -> Vec<Stmt> {
    vec![
        ast::StmtImport {
            range: line(1),
            names: vec![binding("sys"), binding("subprocess")],
        }
        .into(),
        ast::StmtImportFrom {
            range: line(1),
            module: Some("pathlib".into()),
            names: vec![binding("Path")],
            level: None,
        }
        .into(),
    ]
}

fn vector(elts: Vec<Expr>) -> Expr {
    ast::ExprList {
        range: line(4),
        elts,
        ctx: Load,
    }
    .into()
}

fn interpreter() -> Expr {
    attr(id("sys"), "executable")
}

fn prefix() -> Expr {
    vector(vec![interpreter(), text("pkg/start.py")])
}

fn execute(args: Expr) -> Stmt {
    statement(method(id("subprocess"), "run", vec![args]))
}

fn check() -> Stmt {
    statement(method(
        id("self"),
        "assertEqual",
        vec![number(1), number(1)],
    ))
}

fn observed(mut declarations: Vec<Stmt>, mut helpers: Vec<Stmt>, body: Vec<Stmt>) -> Option<u8> {
    helpers.push(function(8, "test_save", &["self"], body));
    declarations.push(class(
        "Run",
        vec![attr(id("unittest"), "TestCase")],
        helpers,
    ));
    analyze_syntax(declarations, "pkg/tests/test_cli.py", Some("pkg/start.py"))
        .get(&("Run".to_string(), "test_save".to_string()))
        .copied()
}

fn package_root(index: Expr) -> Expr {
    let base = method(call("Path", vec![id("__file__")]), "resolve", vec![]);
    lookup(attr(base, "parents"), index)
}

fn package(root: Expr, extra: Vec<Stmt>) -> Option<u8> {
    let mut globals = modules();
    globals.extend([
        assign("ROOT", root),
        assign("CLI", binary(id("ROOT"), Div, text("start.py"))),
        assign("RUNTIME", interpreter()),
        assign("EXECUTABLE", id("RUNTIME")),
        function(
            5,
            "worker",
            &[],
            vec![execute(vector(vec![
                id("EXECUTABLE"),
                call("str", vec![id("CLI")]),
            ]))],
        ),
    ]);
    globals.extend(extra);
    let helper = function(
        6,
        "invoke",
        &["self"],
        vec![returned(call("worker", vec![]))],
    );
    let invoke = || statement(method(id("self"), "invoke", vec![]));
    observed(globals, vec![helper], vec![invoke(), invoke(), check()])
}

#[test]
fn interpreter_alias_and_ancestor_resolution_are_bound_to_the_test_module() {
    assert_eq!(package(package_root(number(1)), vec![]), Some(2));
    let base = call("Path", vec![id("__file__")]);
    assert_eq!(
        package(attr(attr(base, "parent"), "parent"), vec![]),
        Some(2)
    );
    assert_eq!(
        package(binary(package_root(number(2)), Div, text("pkg")), vec![]),
        Some(2)
    );
}

#[test]
fn ancestors_must_have_valid_indexes_and_must_stay_in_the_snapshot() {
    for index in [
        number(0),
        number(-1),
        number(3),
        literal(Constant::Bool(true)),
        literal(Constant::Int((u128::from(u64::MAX) + 2).into())),
    ] {
        assert_eq!(package(package_root(index), vec![]), Some(0));
    }
    assert_eq!(
        package(binary(package_root(number(3)), Div, text("pkg")), vec![]),
        Some(0)
    );
}

#[test]
fn a_second_binding_never_inherits_a_trusted_interpreter_or_helper() {
    let alias = ast::ExprAttribute {
        range: line(7),
        value: id("runtime").into(),
        attr: "executable".into(),
        ctx: Store,
    };
    for changes in [
        vec![assign("EXECUTABLE", text("stub"))],
        vec![
            assign("runtime", id("sys")),
            assign_to(alias.into(), text("stub")),
        ],
        vec![assign("ROOT", id("alternate"))],
        vec![assign("worker", id("replacement"))],
        vec![function(7, "worker", &[], vec![none()])],
    ] {
        assert_eq!(package(package_root(number(1)), changes), Some(0));
    }
}

fn none() -> Stmt {
    returned(literal(Constant::None))
}

fn builder(invalidated: bool) -> Stmt {
    let mut body = vec![assign("cmd", prefix())];
    let options = ast::ExprTuple {
        range: line(4),
        elts: vec![target("key"), target("value")],
        ctx: Store,
    };
    let append = ast::StmtAugAssign {
        range: line(4),
        target: target("cmd").into(),
        op: Add,
        value: vector(vec![id("key"), id("value")]).into(),
    };
    body.push(iterate(
        options.into(),
        method(id("options"), "items", vec![]),
        vec![append.into()],
    ));
    if invalidated {
        body.push(statement(call("vars", vec![])));
    }
    body.push(returned(binary(
        id("cmd"),
        Add,
        call("list", vec![id("args")]),
    )));
    let mut stmt = function(3, "build", &["self"], body);
    let Stmt::FunctionDef(ref mut f) = stmt else {
        unreachable!()
    };
    let arg = |key: &str| {
        Some(Box::new(ast::Arg {
            range: line(3),
            arg: key.into(),
            annotation: None,
            type_comment: None,
        }))
    };
    f.args.vararg = arg("args");
    f.args.kwarg = arg("options");
    stmt
}

#[test]
fn command_builders_can_append_named_and_positional_arguments_without_replacing_the_prefix() {
    let run = |value| execute(method(id("self"), "build", vec![text(value)]));
    let body = vec![run("save"), run("read"), check()];
    assert_eq!(
        observed(modules(), vec![builder(false)], body.clone()),
        Some(2)
    );
    assert_eq!(
        observed(modules(), vec![builder(true)], body.clone()),
        Some(0)
    );
    let mut shadowed = body;
    shadowed.insert(0, assign("self", id("replacement")));
    assert_eq!(observed(modules(), vec![builder(false)], shadowed), Some(0));
}

#[test]
fn only_tail_changes_to_local_argument_lists_can_preserve_the_registered_entry() {
    let append = ast::StmtAugAssign {
        range: line(3),
        target: target("cmd").into(),
        op: Add,
        value: vector(vec![text("read")]).into(),
    };
    let change = ast::ExprSubscript {
        range: line(3),
        value: id("cmd").into(),
        ctx: Store,
        slice: number(1).into(),
    };
    for (op, count) in [
        (Stmt::from(append), 1),
        (assign_to(change.into(), text("other.py")), 0),
    ] {
        assert_eq!(
            observed(
                modules(),
                vec![],
                vec![assign("cmd", prefix()), op, execute(id("cmd")), check()]
            ),
            Some(count)
        );
    }
}

#[test]
fn a_reachable_call_needs_a_later_operative_assertion() {
    assert_eq!(
        observed(modules(), vec![], vec![execute(prefix())]),
        Some(0)
    );
    assert_eq!(
        observed(modules(), vec![], vec![check(), execute(prefix())]),
        Some(0)
    );
    assert_eq!(
        observed(
            modules(),
            vec![],
            vec![execute(prefix()), check(), none(), execute(prefix())]
        ),
        Some(1)
    );
    assert_eq!(
        observed(
            modules(),
            vec![],
            vec![ast::StmtPass { range: line(3) }.into()]
        ),
        None
    );
}
