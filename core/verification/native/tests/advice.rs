use serde_json::json;
use zeekagent_verification::{Probe, python_advice};

fn examples(body: &str) -> Vec<Probe> {
    let content = format!("def use(x):\n    {}\n", body.replace('\n', "\n    "));
    python_advice("app.py", &content).probes
}

fn kinds(body: &str) -> Vec<&'static str> {
    examples(body).into_iter().map(|p| p.kind).collect()
}

#[test]
fn integer_examples_use_inclusive_and_exclusive_neighbors() {
    for (test, expected) in [
        ("3 <= x < 8", json!([2, 3, 7, 8])),
        ("-2 < x <= 3", json!([-2, -1, 3, 4])),
        ("7 >= x > 0", json!([0, 1, 7, 8])),
        ("1 <= x <= 1", json!([0, 1, 2])),
    ] {
        let probes = examples(&format!("return {test}"));
        assert_eq!(probes[0].inputs, expected);
        assert_eq!(probes[0].line, 2);
    }
    assert!(examples("return 0 < x < 1").is_empty());
    assert!(examples("return low <= x < high").is_empty());
}

#[test]
fn digit_examples_are_generated_only_for_recognized_numeric_shapes() {
    let sample = examples(r"return re.fullmatch(r'\d{3}-\d{2}', x)");
    assert_eq!(sample[0].inputs, json!(["111-11", "\u{ff11}11-11"]));
    for code in [
        r"return re.fullmatch(r'\d+', x, re.ASCII)",
        r"return re.fullmatch(r'[0-9]+', x)",
        r"return re.fullmatch(r'(a+)+$' + x, 'x')",
        r"return re.fullmatch(r'\d{9999999}', x)",
        "return x.isascii() and x.isdigit()",
        "return re.match(pattern, x)",
    ] {
        assert!(examples(code).is_empty(), "{code}");
    }
    assert_eq!(kinds("return x.isdigit()"), ["digit_identity"]);
}

#[test]
fn date_parsing_and_arithmetic_respect_rethrow_and_protected_calls() {
    assert_eq!(kinds("date.fromisoformat(x)\nreturn x"), ["raw_identity"]);
    let action = "return date.fromisoformat(x)+timedelta(days=1)";
    assert_eq!(kinds(action), ["date_limit"]);
    let caught =
        format!("try:\n    {action}\nexcept (ValueError, ArithmeticError) as error:\n    ");
    for handler in ["return None", "raise ValueError('bad date')"] {
        assert!(examples(&format!("{caught}{handler}")).is_empty());
    }
    for handler in ["raise", "raise error"] {
        assert_eq!(kinds(&format!("{caught}{handler}")), ["date_limit"]);
    }
    assert!(examples("return date.fromisoformat(x).isoformat()").is_empty());
}

#[test]
fn guarded_json_and_reassigned_values_are_not_direct_unchecked_lookups() {
    for source in [
        "return json.loads(x)['tag']",
        "doc = json.load(x)\nreturn doc['tag']",
        "try:\n    return json.loads(x)['tag']\nexcept Exception:\n    raise",
    ] {
        let sample = examples(source);
        assert_eq!(sample[0].kind, "decoded_shape");
        assert_eq!(sample[0].inputs, json!([{}, [], null]));
        assert!(!json!(sample).to_string().contains("tag"));
    }
    for source in [
        "obj = json.loads(x)\nobj = validate(obj)\nreturn obj['tag']",
        "obj = json.loads(x)\nif 'tag' not in obj:\n    return None\nreturn obj['tag']",
        "try:\n    return json.loads(x)['tag']\nexcept (KeyError,TypeError):\n    return None",
        "return json.loads(x, object_hook=validate)['tag']",
    ] {
        assert!(examples(source).is_empty(), "{source}");
    }
}

#[test]
fn logical_guards_do_not_leak_between_scopes() {
    assert_eq!(
        kinds("def inner(x):\n    return isinstance(x, bool)\nreturn isinstance(x,int)"),
        ["boolean_integer"]
    );
    assert!(examples("return isinstance(x,int) and not isinstance(x,bool)").is_empty());
    assert_eq!(kinds("return float(x)<0"), ["nonfinite_range"]);
    assert!(examples("n=float(x)\nreturn math.isfinite(n) and n>=0").is_empty());
}

#[test]
fn transaction_cleanup_is_checked_even_in_tests() {
    let src = "with sqlite3.connect(x) as c:\n    c.execute('select 1')\n";
    assert_eq!(kinds(src), ["open_connection"]);
    let sample = python_advice("tests/unit.py", &format!("{src}y=isinstance(x,int)"));
    assert_eq!(sample.probes.len(), 1);
    assert_eq!(sample.probes[0].kind, "open_connection");
    assert!(examples(&format!("{src}c.close()")).is_empty());
    assert!(examples("with closing(sqlite3.connect(x)) as c:\n    pass").is_empty());
    assert_eq!(
        kinds("try:\n    apply(x)\nfinally:\n    db.commit()"),
        ["commit_on_error"]
    );
}

#[test]
fn suggestions_are_bounded_and_do_not_depend_on_code_execution() {
    assert!(examples("if").is_empty());
    assert!(examples(&format!("return {}1{}", "(".repeat(400), ")".repeat(400))).is_empty());
    assert!(examples(&format!("isinstance(x, int)\n#{}", "a".repeat(128 * 1024))).is_empty());
    let src = "raise RuntimeError('never run')\nx.isdigit()\nx.isdigit()\nisinstance(x,int)\n2 < x <= 5\nfloat(x)\njson.loads(x)['a']";
    assert_eq!(
        kinds(src),
        [
            "digit_identity",
            "boolean_integer",
            "range_edges",
            "nonfinite_range"
        ]
    );
}

const SUITE: &str = "class Samples(unittest.TestCase):\n    def test_a(self): pass\n    def test_load_test(self): pass\n";

#[test]
fn unittest_groups_are_exact_disjoint_named_methods() {
    let split = python_advice("project/test_rates.py", SUITE)
        .groups
        .unwrap();
    assert_eq!(split.quick, ["test_rates.Samples.test_a"]);
    assert_eq!(split.benchmark, ["test_rates.Samples.test_load_test"]);
}

#[test]
fn ambiguous_or_custom_test_collection_never_generates_shortcuts() {
    for source in [
        SUITE.repeat(2),
        format!("@decorator\n{SUITE}"),
        format!("def load_tests(a,b,c): pass\n{SUITE}"),
        format!("{SUITE}    def test_a(self): pass\n"),
        SUITE.replace("unittest.TestCase", "Custom"),
        SUITE.replace("def test_a", "async def test_a"),
        SUITE.replace("test_load_test", "test_loader"),
    ] {
        assert!(
            python_advice("checks/test_rates.py", &source)
                .groups
                .is_none()
        );
    }
    for path in [
        "test_rates.py",
        "../test_rates.py",
        "checks/test_bad-name.py",
        "x/y.py",
    ] {
        assert!(python_advice(path, SUITE).groups.is_none());
    }
}

#[test]
fn dynamic_conversions_expose_values_that_can_collapse_to_one_representation() {
    for (body, expected) in [
        (
            "return datetime.fromisoformat(x.replace('Z', '+00:00')).isoformat()",
            json!([
                "2000-01-01T00:00:00.1234561+00:00",
                "2000-01-01T00:00:00.1234569+00:00"
            ]),
        ),
        (
            "return dt.time.fromisoformat(x)",
            json!(["00:00:00.1234561", "00:00:00.1234569"]),
        ),
        ("return round(float(x), 2)", json!(["1.001", "1.002"])),
        (
            "return int(float(x))",
            json!(["9007199254740992", "9007199254740993"]),
        ),
    ] {
        let probes = examples(body);
        let loss = probes
            .iter()
            .find(|p| p.kind == "precision_loss")
            .expect(body);
        assert_eq!(loss.line, 2);
        assert_eq!(loss.inputs, expected);
    }
}

#[test]
fn statically_fixed_values_and_unknown_parsers_do_not_imply_precision_loss() {
    for body in [
        "return datetime.fromisoformat('2000-01-02T05:06:07')",
        "return custom.fromisoformat(x)",
        "return round(1.11,1)",
        "return round(x,digits)",
        "return round(x,1000000)",
        "return time.fromisoformat('12:10:00')",
        "return date.fromisoformat(x)",
        "return int('42')",
    ] {
        assert!(!kinds(body).contains(&"precision_loss"), "{body}");
    }
}

#[test]
fn a_decoded_collection_keeps_its_origin_through_a_local_consumer() {
    let code = r#"class Catalog:
    def update(self, rows):
        for index, row in enumerate(rows, 1):
            meta, options = row['private_key'], row['other']
            if meta.get('private_value') is None:
                return index
def ingest(payload):
    records = json.loads(payload)
    target = Catalog()
    target.update(records['internal_rows'])
"#;
    let findings = python_advice("app.py", code).probes;
    let shape = findings.iter().find(|r| r.kind == "mapping_shape").unwrap();
    assert_eq!(shape.line, 5);
    assert_eq!(shape.inputs, json!([null, [], 0, ""]));
    let public = json!(findings).to_string();
    assert!(!public.contains("private") && !public.contains("internal_rows"));
}

#[test]
fn decoding_does_not_prove_the_type_of_each_child_access() {
    for body in [
        "return json.loads(x).get('secret')",
        "data=json.loads(x)\nreturn data['tag'].items()",
        "data=json.loads(x)\nchild = data.get('tag')\nreturn child.get('name')",
        "data=json.loads(x)\nfor v in data:\n    print(v.keys())",
        "try:\n    data=json.loads(x)\n    return data.get('nested',{}).get('field')\nexcept (TypeError,KeyError):\n    return None",
        "data=json.loads(x)\ntry:\n    return data.get('k')\nexcept Exception:\n    raise",
    ] {
        assert!(kinds(body).contains(&"mapping_shape"), "{body}");
    }
}

#[test]
fn typed_local_and_unknown_values_do_not_inherit_a_decoded_shape() {
    for body in [
        "doc=json.loads(x)\nif not isinstance(doc,dict):\n    return None\nreturn doc.get('a')",
        "doc=json.loads(x)\ntry:\n    return doc.get('a')\nexcept AttributeError:\n    return None",
        "doc=json.loads(x)\ndoc=validate(doc)\nreturn doc.get('a')",
        "doc=json.loads(x)\nother={}\nreturn other.get('a')",
        "doc=json.loads(x)\ndef inner(doc):\n    return doc.get('a')\nreturn inner({})",
        "return x.get('shape')",
        "return json.loads(x,object_hook=normalize).get('a')",
        "return json.loads(x) and {'literal':42}.get('a')",
    ] {
        assert!(!kinds(body).contains(&"mapping_shape"), "{body}");
    }
}

#[test]
fn unknown_rebindings_end_the_original_data_flow() {
    for body in [
        "doc=json.loads(x)\ndoc, other = sanitize()\nreturn doc.get('key')",
        "doc=json.loads(x)\nfor doc, num in other:\n    print(doc.get('key'))",
        "doc=json.loads(x)\nwith resource() as doc:\n    return doc.get('key')",
    ] {
        assert!(!kinds(body).contains(&"mapping_shape"), "{body}");
    }
}

#[test]
fn only_resolved_local_functions_propagate_decoded_arguments() {
    let consumer = "def consume(value):\n    return value.get('id')\n";
    for (rest, expected) in [
        ("def read(x):\n    return consume(json.loads(x))\n", true),
        (
            "def read(x,consume):\n    return consume(json.loads(x))\n",
            false,
        ),
        (
            "def read(x):\n    consume = external\n    return consume(json.loads(x))\n",
            false,
        ),
        (
            "def read(x):\n    return other.consume(json.loads(x))\n",
            false,
        ),
        (
            "def consume(node): return 0\nconsume(json.loads(x))\n",
            false,
        ),
    ] {
        let found = python_advice("app.py", &format!("{consumer}{rest}")).probes;
        assert_eq!(
            found.iter().any(|p| p.kind == "mapping_shape"),
            expected,
            "{rest}"
        );
    }
}

#[test]
fn decoded_items_reach_a_helper_through_an_instance_receiver() {
    let src = r#"class Canvas:
    def import_all(owner, rows):
        for row in rows:
            owner.draw(row['part'])

    def draw(owner, part):
        return part.get("shade")

def load(text):
    screen = Canvas()
    screen.import_all(json.loads(text)['layers'])
"#;
    let values = python_advice("library.py", src).probes;
    let hit = values.iter().find(|p| p.kind == "mapping_shape").unwrap();
    assert_eq!(hit.line, 7);
    assert!(!json!(hit).to_string().contains("part"));
    for change in [
        src.replace("owner.draw", "worker.draw"),
        src.replace("owner.draw", "owner = replacement\n            owner.draw"),
        src.replace("    def draw", "    @staticmethod\n    def draw"),
        src.replace("    def import_all", "    @decorated\n    def import_all"),
        src.replace(
            "return part.get",
            "if not isinstance(part, dict): return\n        return part.get",
        ),
    ] {
        assert!(
            !python_advice("library.py", &change)
                .probes
                .iter()
                .any(|p| p.kind == "mapping_shape"),
            "{change}"
        );
    }
}

#[test]
fn internal_measurements_and_fixed_calendar_origins_are_not_external_inputs() {
    let body = r#"start = time.perf_counter()
base = dt.datetime(2000, 1, 1)
value = base + dt.timedelta(minutes=x)
duration = time.perf_counter() - start
print(round(duration, 3))
return value"#;
    assert!(kinds(body).is_empty());
    let active = body
        .replace(
            "dt.datetime(2000, 1, 1)",
            "dt.datetime.strptime(x, '%Y-%m-%d')",
        )
        .replace(
            "print(round(duration, 3))",
            "duration = float(x)\nprint(round(duration, 3))",
        );
    let values = examples(&active);
    assert!(
        values
            .iter()
            .any(|p| p.kind == "precision_loss" && p.line == 7)
    );
    assert!(values.iter().any(|p| p.kind == "date_limit"));
}

#[test]
fn derived_dates_do_not_inherit_an_external_origin_from_a_constant_constructor() {
    let expr = "base = date(2001, 4, 1)\nfirst = base + timedelta(days=delta)\nreturn first + timedelta(days=1)";
    assert!(kinds(expr).is_empty());
    assert!(kinds(&expr.replace("2001", "x")).contains(&"date_limit"));
}
