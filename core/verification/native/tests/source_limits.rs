//! The inspector reads syntax only. A known probe distinguishes a complete
//! parse from a declined file without accepting partial observations.
use zeekagent_verification::python_advice;

fn inspected(body: &str) -> bool {
    let source = format!("flag = isinstance(value, int)\n{body}\n");
    python_advice("tools/inspect.py", &source)
        .probes
        .iter()
        .any(|hint| hint.kind == "boolean_integer")
}

#[test]
fn normal_cli_formatting_and_debug_fields_keep_their_analysis() {
    assert!(inspected(
        r#"heading = f"{{items}} {row['name']!r} {count=:05}"
description = f"{f'ID-{identifier}':>10} {amount:{width}.{precision}f}"
command = [sys.executable, f"{entry}.py", "--id", rf"{group}\{index}"]
assert f"{result.returncode}: {result.stderr}" == wanted"#
    ));
}

#[test]
fn an_expression_nested_inside_a_formatted_literal_has_a_depth_limit() {
    let member = format!("value{}", ".real".repeat(80));
    assert!(!inspected(&format!(r#"line = f"{{f'{{{member}}}'}}""#)));
}

#[test]
fn a_format_specification_cannot_hide_a_chain_of_calls() {
    let spec = format!("width{}", "()".repeat(80));
    assert!(!inspected(&format!("label = f'{{value:{{{spec}}}}}'")));
}

#[test]
fn separators_do_not_evade_the_integer_size_limit() {
    let number = "1_".repeat(5000);
    assert!(!inspected(&format!("seed = {number}7")));
}

#[test]
fn a_radix_literal_cannot_evade_the_integer_size_limit() {
    assert!(!inspected(&format!("seed = 0x{}", "f".repeat(5000))));
}

#[test]
fn a_flat_operator_chain_cannot_build_a_deep_recursive_tree() {
    assert!(!inspected(&format!("sum = a{}", "+a".repeat(80))));
}

#[test]
fn successive_calls_are_bounded_even_when_delimiters_close_immediately() {
    assert!(!inspected(&format!("out = fn{}", "()".repeat(80))));
}

#[test]
fn a_long_conditional_chain_is_nested_despite_flat_indentation() {
    let chain = "elif value: pass\n".repeat(64);
    assert!(!inspected(&format!("if first: pass\n{chain}")));
}

#[test]
fn independent_statements_have_independent_limits() {
    assert!(inspected(&"if first: pass\nelif last: pass\n".repeat(80)));
}

#[test]
fn a_dense_file_has_a_total_lexical_work_limit() {
    assert!(!inspected(&"x=0\n".repeat(9000)));
}

#[test]
fn a_flat_sequence_inside_a_field_shares_the_statement_limit() {
    let items = "1,".repeat(256);
    assert!(!inspected(&format!("label = f'{{[{items}]}}'")));
}

#[test]
fn keyword_operators_in_nested_fields_count_toward_the_tree_depth() {
    let chain = "not ".repeat(80);
    assert!(!inspected(&format!("label = f'{{{chain}is_valid}}'")));
}
