//! Analyzer regressions use typed syntax and synthetic line offsets only.
use super::{FileAdvice, Probe, inspect, python_advice};
use crate::cli::fixtures::*;
use rustpython_ast::{
    self as ast,
    CmpOp::{self, *},
    Expr,
    ExprContext::{Load, Store},
    Operator::{Add, Sub},
    Stmt,
};
use serde_json::json;

fn parsed(path: &str, syntax: Vec<Stmt>) -> FileAdvice {
    inspect(path, &"\n".repeat(20), || Some(syntax))
}

fn examples(body: Vec<Stmt>) -> Vec<Probe> {
    parsed("app.py", vec![function(1, "use", &["x"], body)]).probes
}

fn kinds(body: Vec<Stmt>) -> Vec<&'static str> {
    examples(body).into_iter().map(|p| p.kind).collect()
}

fn compare(left: Expr, ops: Vec<CmpOp>, comparators: Vec<Expr>) -> Expr {
    ast::ExprCompare {
        range: line(2),
        left: left.into(),
        ops,
        comparators,
    }
    .into()
}

fn bounds(a: Expr, lower: CmpOp, upper: CmpOp, b: Expr) -> Stmt {
    returned(compare(a, vec![lower, upper], vec![id("x"), b]))
}

fn shape(key: &str, kind: &str) -> Stmt {
    statement(call("isinstance", vec![id(key), id(kind)]))
}

fn decoded() -> Expr {
    method(id("json"), "loads", vec![id("x")])
}

fn transformed() -> Expr {
    ast::ExprCall {
        range: line(2),
        func: attr(id("json"), "loads").into(),
        args: vec![id("x")],
        keywords: vec![ast::Keyword {
            range: line(2),
            arg: Some("object_hook".into()),
            value: id("validate"),
        }],
    }
    .into()
}

fn reject(exc: Option<Expr>) -> Stmt {
    ast::StmtRaise {
        range: line(5),
        exc: exc.map(Box::new),
        cause: None,
    }
    .into()
}

fn protected(body: Vec<Stmt>, errors: &[&str], handler: Stmt) -> Stmt {
    let types = ast::ExprTuple {
        range: line(4),
        elts: errors.iter().map(|err| id(err)).collect(),
        ctx: Load,
    };
    let handler = ast::ExceptHandlerExceptHandler {
        range: line(4),
        type_: Some(Box::new(types.into())),
        name: Some("error".into()),
        body: vec![handler],
    };
    ast::StmtTry {
        range: line(2),
        body,
        handlers: vec![handler.into()],
        orelse: vec![],
        finalbody: vec![],
    }
    .into()
}

fn none() -> Stmt {
    returned(literal(ast::Constant::None))
}

#[test]
fn integer_examples_use_inclusive_and_exclusive_neighbors() {
    for (left, low, high, right, expected) in [
        (3, LtE, Lt, 8, json!([2, 3, 7, 8])),
        (-2, Lt, LtE, 3, json!([-2, -1, 3, 4])),
        (7, GtE, Gt, 0, json!([0, 1, 7, 8])),
        (1, LtE, LtE, 1, json!([0, 1, 2])),
    ] {
        let probes = examples(vec![bounds(number(left), low, high, number(right))]);
        assert_eq!(probes[0].inputs, expected);
        assert_eq!(probes[0].line, 2);
    }
    assert!(examples(vec![bounds(number(0), Lt, Lt, number(1))]).is_empty());
    assert!(examples(vec![bounds(id("low"), LtE, Lt, id("high"))]).is_empty());
}

#[test]
fn digit_examples_are_generated_only_for_recognized_numeric_shapes() {
    let test = |pattern| returned(method(id("re"), "fullmatch", vec![pattern, id("x")]));
    let sample = examples(vec![test(text(r"\d{3}-\d{2}"))]);
    assert_eq!(sample[0].inputs, json!(["111-11", "\u{ff11}11-11"]));
    let digit = returned(method(id("x"), "isdigit", vec![]));
    for nodes in [
        vec![returned(method(
            id("re"),
            "fullmatch",
            vec![text(r"\d+"), id("x"), attr(id("re"), "ASCII")],
        ))],
        vec![test(text("[0-9]+"))],
        vec![test(binary(text("(a+)+$"), Add, id("x")))],
        vec![test(text(r"\d{9999999}"))],
        vec![statement(method(id("x"), "isascii", vec![])), digit.clone()],
        vec![returned(method(
            id("re"),
            "match",
            vec![id("pattern"), id("x")],
        ))],
    ] {
        assert!(examples(nodes).is_empty());
    }
    assert_eq!(kinds(vec![digit]), ["digit_identity"]);
}

#[test]
fn date_parsing_and_arithmetic_respect_rethrow_and_protected_calls() {
    let date = || method(id("date"), "fromisoformat", vec![id("x")]);
    assert_eq!(
        kinds(vec![statement(date()), returned(id("x"))]),
        ["raw_identity"]
    );
    let action = || returned(binary(date(), Add, call("timedelta", vec![number(1)])));
    assert_eq!(kinds(vec![action()]), ["date_limit"]);
    let caught = |handler| {
        vec![protected(
            vec![action()],
            &["ValueError", "ArithmeticError"],
            handler,
        )]
    };
    for handler in [
        none(),
        reject(Some(call("ValueError", vec![text("bad date")]))),
    ] {
        assert!(examples(caught(handler)).is_empty());
    }
    for handler in [reject(None), reject(Some(id("error")))] {
        assert_eq!(kinds(caught(handler)), ["date_limit"]);
    }
    assert!(examples(vec![returned(method(date(), "isoformat", vec![]))]).is_empty());
}

#[test]
fn guarded_json_and_reassigned_values_are_not_direct_unchecked_lookups() {
    let lookup = |value| returned(lookup(value, text("tag")));
    for nodes in [
        vec![lookup(decoded())],
        vec![
            assign("doc", method(id("json"), "load", vec![id("x")])),
            lookup(id("doc")),
        ],
        vec![protected(
            vec![lookup(decoded())],
            &["Exception"],
            reject(None),
        )],
    ] {
        let sample = examples(nodes);
        assert_eq!(sample[0].kind, "decoded_shape");
        assert_eq!(sample[0].inputs, json!([{}, [], null]));
        assert!(!json!(sample).to_string().contains("tag"));
    }
    for nodes in [
        vec![
            assign("obj", decoded()),
            assign("obj", call("validate", vec![id("obj")])),
            lookup(id("obj")),
        ],
        vec![
            assign("obj", decoded()),
            statement(compare(text("tag"), vec![NotIn], vec![id("obj")])),
            lookup(id("obj")),
        ],
        vec![protected(
            vec![lookup(decoded())],
            &["KeyError", "TypeError"],
            none(),
        )],
        vec![lookup(transformed())],
    ] {
        assert!(examples(nodes).is_empty());
    }
}

#[test]
fn logical_guards_do_not_leak_between_scopes() {
    let integer = || shape("x", "int");
    let boolean = || shape("x", "bool");
    assert_eq!(
        kinds(vec![
            function(2, "inner", &["x"], vec![boolean()]),
            integer()
        ]),
        ["boolean_integer"]
    );
    assert!(examples(vec![integer(), boolean()]).is_empty());
    let converted = || call("float", vec![id("x")]);
    assert_eq!(
        kinds(vec![returned(compare(
            converted(),
            vec![Lt],
            vec![number(0)]
        ))]),
        ["nonfinite_range"]
    );
    assert!(
        examples(vec![
            assign("n", converted()),
            statement(method(id("math"), "isfinite", vec![id("n")])),
            returned(compare(id("n"), vec![GtE], vec![number(0)]))
        ])
        .is_empty()
    );
}

#[test]
fn transaction_cleanup_is_checked_even_in_tests() {
    let connect = || method(id("sqlite3"), "connect", vec![id("x")]);
    let block = || {
        resource(
            connect(),
            "c",
            vec![statement(method(
                id("c"),
                "execute",
                vec![text("select 1")],
            ))],
        )
    };
    assert_eq!(kinds(vec![block()]), ["open_connection"]);
    let sample = inspect("tests/unit.py", "sqlite3", || {
        Some(vec![block(), shape("x", "int")])
    });
    assert_eq!(sample.probes.len(), 1);
    assert_eq!(sample.probes[0].kind, "open_connection");
    assert!(examples(vec![block(), statement(method(id("c"), "close", vec![]))]).is_empty());
    assert!(
        examples(vec![resource(
            call("closing", vec![connect()]),
            "c",
            vec![none()]
        )])
        .is_empty()
    );
    let cleanup = ast::StmtTry {
        range: line(2),
        body: vec![statement(call("apply", vec![id("x")]))],
        handlers: vec![],
        orelse: vec![],
        finalbody: vec![statement(method(id("db"), "commit", vec![]))],
    };
    assert_eq!(kinds(vec![cleanup.into()]), ["commit_on_error"]);
}

#[test]
fn suggestions_are_bounded_and_do_not_depend_on_execution() {
    for invalid in ["\0".into(), "(".repeat(400), "{".repeat(128 * 1024 + 1)] {
        assert!(python_advice("app.py", &invalid).probes.is_empty());
    }
    let digit = || statement(method(id("x"), "isdigit", vec![]));
    let nodes = vec![
        reject(Some(call("RuntimeError", vec![text("never run")]))),
        digit(),
        digit(),
        shape("x", "int"),
        bounds(number(2), Lt, LtE, number(5)),
        statement(call("float", vec![id("x")])),
        statement(lookup(decoded(), text("a"))),
    ];
    assert_eq!(
        kinds(nodes),
        [
            "digit_identity",
            "boolean_integer",
            "range_edges",
            "nonfinite_range"
        ]
    );
}

fn method_test(name: &str) -> Stmt {
    function(2, name, &["self"], vec![none()])
}
fn tests() -> Vec<Stmt> {
    vec![method_test("test_a"), method_test("test_load_test")]
}
fn suite(methods: Vec<Stmt>) -> Stmt {
    class("Samples", vec![attr(id("unittest"), "TestCase")], methods)
}
fn sample() -> Stmt {
    suite(tests())
}

#[test]
fn unittest_groups_are_exact_disjoint_named_methods() {
    let split = parsed("project/test_rates.py", vec![sample()])
        .groups
        .unwrap();
    assert_eq!(split.quick, ["test_rates.Samples.test_a"]);
    assert_eq!(split.benchmark, ["test_rates.Samples.test_load_test"]);
}

#[test]
fn ambiguous_or_custom_test_collection_never_generates_shortcuts() {
    let asynchronous = ast::StmtAsyncFunctionDef {
        range: line(2),
        name: "test_a".into(),
        args: parameters(&["self"]),
        body: vec![none()],
        decorator_list: vec![],
        returns: None,
        type_comment: None,
        type_params: vec![],
    };
    for nodes in [
        vec![sample(), sample()],
        vec![decorated(sample(), "decorator")],
        vec![
            function(2, "load_tests", &["a", "b", "c"], vec![none()]),
            sample(),
        ],
        vec![suite([tests(), vec![method_test("test_a")]].concat())],
        vec![class("Samples", vec![id("Custom")], tests())],
        vec![suite(vec![
            asynchronous.into(),
            method_test("test_load_test"),
        ])],
        vec![suite(vec![
            method_test("test_a"),
            method_test("test_loader"),
        ])],
    ] {
        assert!(parsed("checks/test_rates.py", nodes).groups.is_none());
    }
    for path in [
        "test_rates.py",
        "../test_rates.py",
        "checks/test_bad-name.py",
        "x/y.py",
    ] {
        assert!(parsed(path, vec![sample()]).groups.is_none());
    }
}

#[test]
fn dynamic_conversions_expose_values_that_can_collapse_to_one_representation() {
    let input = || id("x");
    let timestamp = method(input(), "replace", vec![text("Z"), text("+00:00")]);
    let parsed = method(id("datetime"), "fromisoformat", vec![timestamp]);
    for (expr, expected) in [
        (
            method(parsed, "isoformat", vec![]),
            json!([
                "2000-01-01T00:00:00.1234561+00:00",
                "2000-01-01T00:00:00.1234569+00:00"
            ]),
        ),
        (
            method(attr(id("dt"), "time"), "fromisoformat", vec![input()]),
            json!(["00:00:00.1234561", "00:00:00.1234569"]),
        ),
        (
            call("round", vec![call("float", vec![input()]), number(2)]),
            json!(["1.001", "1.002"]),
        ),
        (
            call("int", vec![call("float", vec![input()])]),
            json!(["9007199254740992", "9007199254740993"]),
        ),
    ] {
        let probes = examples(vec![returned(expr)]);
        let loss = probes.iter().find(|p| p.kind == "precision_loss").unwrap();
        assert_eq!(loss.line, 2);
        assert_eq!(loss.inputs, expected);
    }
}

#[test]
fn statically_fixed_values_and_unknown_parsers_do_not_imply_precision_loss() {
    for expr in [
        method(
            id("datetime"),
            "fromisoformat",
            vec![text("2000-01-02T05:06:07")],
        ),
        method(id("custom"), "fromisoformat", vec![id("x")]),
        call(
            "round",
            vec![literal(ast::Constant::Float(1.11)), number(1)],
        ),
        call("round", vec![id("x"), id("digits")]),
        call("round", vec![id("x"), number(1000000)]),
        method(id("time"), "fromisoformat", vec![text("12:10:00")]),
        method(id("date"), "fromisoformat", vec![id("x")]),
        call("int", vec![text("42")]),
    ] {
        assert!(!kinds(vec![returned(expr)]).contains(&"precision_loss"));
    }
}

fn unpack(left: &str, right: &str) -> Expr {
    ast::ExprTuple {
        range: line(3),
        elts: vec![target(left), target(right)],
        ctx: Store,
    }
    .into()
}

fn get(obj: Expr, key: &str) -> Expr {
    method(obj, "get", vec![text(key)])
}

fn map() -> Expr {
    ast::ExprDict {
        range: line(2),
        keys: vec![],
        values: vec![],
    }
    .into()
}

#[test]
fn a_decoded_collection_keeps_its_origin_through_a_local_consumer() {
    let fields = ast::ExprTuple {
        range: line(4),
        ctx: Load,
        elts: vec![
            lookup(id("row"), text("private_key")),
            lookup(id("row"), text("other")),
        ],
    };
    let values = call("enumerate", vec![id("rows"), number(1)]);
    let body = vec![
        assign_to(unpack("meta", "options"), fields.into()),
        statement(invoke_at(
            5,
            attr(id("meta"), "get"),
            vec![text("private_value")],
        )),
    ];
    let update = function(
        2,
        "update",
        &["self", "rows"],
        vec![iterate(unpack("index", "row"), values, body)],
    );
    let ingest = function(
        7,
        "ingest",
        &["x"],
        vec![
            assign("records", decoded()),
            assign("target", call("Catalog", vec![])),
            statement(method(
                id("target"),
                "update",
                vec![lookup(id("records"), text("internal_rows"))],
            )),
        ],
    );
    let findings = parsed(
        "app.py",
        vec![class("Catalog", vec![], vec![update]), ingest],
    )
    .probes;
    let shape = findings.iter().find(|r| r.kind == "mapping_shape").unwrap();
    assert_eq!(shape.line, 5);
    assert_eq!(shape.inputs, json!([null, [], 0, ""]));
    let public = json!(findings).to_string();
    assert!(!public.contains("private") && !public.contains("internal_rows"));
}

#[test]
fn decoding_does_not_prove_the_type_of_each_child_access() {
    let data = || assign("data", decoded());
    let nested = method(id("data"), "get", vec![text("nested"), map()]);
    for nodes in [
        vec![returned(get(decoded(), "secret"))],
        vec![
            data(),
            returned(method(lookup(id("data"), text("tag")), "items", vec![])),
        ],
        vec![
            data(),
            assign("child", get(id("data"), "tag")),
            returned(get(id("child"), "name")),
        ],
        vec![
            data(),
            iterate(
                target("v"),
                id("data"),
                vec![statement(method(id("v"), "keys", vec![]))],
            ),
        ],
        vec![protected(
            vec![data(), returned(get(nested, "field"))],
            &["TypeError", "KeyError"],
            none(),
        )],
        vec![
            data(),
            protected(
                vec![returned(get(id("data"), "k"))],
                &["Exception"],
                reject(None),
            ),
        ],
    ] {
        assert!(kinds(nodes).contains(&"mapping_shape"));
    }
}

#[test]
fn typed_local_and_unknown_values_do_not_inherit_a_decoded_shape() {
    let data = || assign("doc", decoded());
    let field = || returned(get(id("doc"), "a"));
    for nodes in [
        vec![data(), shape("doc", "dict"), field()],
        vec![
            data(),
            protected(vec![field()], &["AttributeError"], none()),
        ],
        vec![
            data(),
            assign("doc", call("validate", vec![id("doc")])),
            field(),
        ],
        vec![
            data(),
            assign("other", map()),
            returned(get(id("other"), "a")),
        ],
        vec![
            data(),
            function(3, "inner", &["doc"], vec![field()]),
            returned(call("inner", vec![map()])),
        ],
        vec![returned(get(id("x"), "shape"))],
        vec![returned(get(transformed(), "a"))],
        vec![statement(decoded()), returned(get(map(), "a"))],
    ] {
        assert!(!kinds(nodes).contains(&"mapping_shape"));
    }
}

#[test]
fn unknown_rebindings_end_the_original_data_flow() {
    let data = || assign("doc", decoded());
    let field = || returned(get(id("doc"), "key"));
    for nodes in [
        vec![
            data(),
            assign_to(unpack("doc", "other"), call("sanitize", vec![])),
            field(),
        ],
        vec![
            data(),
            iterate(unpack("doc", "num"), id("other"), vec![field()]),
        ],
        vec![
            data(),
            resource(call("resource", vec![]), "doc", vec![field()]),
        ],
    ] {
        assert!(!kinds(nodes).contains(&"mapping_shape"));
    }
}

#[test]
fn only_resolved_local_functions_propagate_decoded_arguments() {
    let consumer = || {
        function(
            1,
            "consume",
            &["value"],
            vec![returned(get(id("value"), "id"))],
        )
    };
    let use_value = || returned(call("consume", vec![decoded()]));
    for (mut rest, expected) in [
        (vec![function(3, "read", &["x"], vec![use_value()])], true),
        (
            vec![function(3, "read", &["x", "consume"], vec![use_value()])],
            false,
        ),
        (
            vec![function(
                3,
                "read",
                &["x"],
                vec![assign("consume", id("external")), use_value()],
            )],
            false,
        ),
        (
            vec![function(
                3,
                "read",
                &["x"],
                vec![returned(method(id("other"), "consume", vec![decoded()]))],
            )],
            false,
        ),
        (
            vec![
                function(3, "consume", &["node"], vec![returned(number(0))]),
                statement(call("consume", vec![decoded()])),
            ],
            false,
        ),
    ] {
        rest.insert(0, consumer());
        let found = parsed("app.py", rest).probes;
        assert_eq!(found.iter().any(|p| p.kind == "mapping_shape"), expected);
    }
}

#[test]
fn decoded_items_reach_a_helper_through_an_instance_receiver() {
    for change in [
        "none",
        "foreign",
        "overwrite",
        "static",
        "decorated",
        "guard",
    ] {
        let receiver = if change == "foreign" {
            "worker"
        } else {
            "owner"
        };
        let mut items = vec![statement(method(
            id(receiver),
            "draw",
            vec![lookup(id("row"), text("part"))],
        ))];
        if change == "overwrite" {
            items.insert(0, assign("owner", id("replacement")));
        }
        let mut import = function(
            2,
            "import_all",
            &["owner", "rows"],
            vec![iterate(target("row"), id("rows"), items)],
        );
        let mut operations = vec![returned(invoke_at(
            7,
            attr(id("part"), "get"),
            vec![text("shade")],
        ))];
        if change == "guard" {
            operations.insert(0, shape("part", "dict"));
        }
        let mut draw = function(6, "draw", &["owner", "part"], operations);
        if change == "static" {
            draw = decorated(draw, "staticmethod");
        }
        if change == "decorated" {
            import = decorated(import, "decorated");
        }
        let load = function(
            9,
            "load",
            &["x"],
            vec![
                assign("screen", call("Canvas", vec![])),
                statement(method(
                    id("screen"),
                    "import_all",
                    vec![lookup(decoded(), text("layers"))],
                )),
            ],
        );
        let values = parsed(
            "library.py",
            vec![class("Canvas", vec![], vec![import, draw]), load],
        )
        .probes;
        let hit = values.iter().find(|p| p.kind == "mapping_shape");
        if change == "none" {
            let hit = hit.unwrap();
            assert_eq!(hit.line, 7);
            assert!(!json!(hit).to_string().contains("part"));
        } else {
            assert!(hit.is_none(), "{change}");
        }
    }
}

#[test]
fn internal_measurements_and_fixed_calendar_origins_are_not_external_inputs() {
    let clock = || method(id("time"), "perf_counter", vec![]);
    let data = |base: Expr, external| {
        let mut sequence = vec![
            assign("start", clock()),
            assign("base", base),
            assign(
                "value",
                binary(
                    id("base"),
                    Add,
                    method(id("dt"), "timedelta", vec![id("x")]),
                ),
            ),
            assign("duration", binary(clock(), Sub, id("start"))),
        ];
        if external {
            sequence.push(assign("duration", call("float", vec![id("x")])));
        }
        sequence.push(statement(invoke_at(
            7,
            id("round"),
            vec![id("duration"), number(3)],
        )));
        sequence.push(returned(id("value")));
        sequence
    };
    let fixed = method(
        id("dt"),
        "datetime",
        vec![number(2000), number(1), number(1)],
    );
    assert!(kinds(data(fixed, false)).is_empty());
    let active = method(
        attr(id("dt"), "datetime"),
        "strptime",
        vec![id("x"), text("%Y-%m-%d")],
    );
    let values = examples(data(active, true));
    assert!(
        values
            .iter()
            .any(|p| p.kind == "precision_loss" && p.line == 7)
    );
    assert!(values.iter().any(|p| p.kind == "date_limit"));
}

#[test]
fn derived_dates_do_not_inherit_an_external_origin_from_a_constant_constructor() {
    let data = |year| {
        vec![
            assign("base", call("date", vec![year, number(4), number(1)])),
            assign(
                "first",
                binary(id("base"), Add, call("timedelta", vec![id("delta")])),
            ),
            returned(binary(id("first"), Add, call("timedelta", vec![number(1)]))),
        ]
    };
    assert!(kinds(data(number(2001))).is_empty());
    assert!(kinds(data(id("x"))).contains(&"date_limit"));
}
