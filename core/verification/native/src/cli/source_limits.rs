//! Exercise inspection costs with lexical data only.
use super::{Tok, bounded_numbers, bounded_tokens};
use rustpython_parser::StringKind;

fn accepted(tokens: impl IntoIterator<Item = Tok>) -> bool {
    bounded_tokens(
        tokens
            .into_iter()
            .map(|token| Ok((token, Default::default()))),
    )
    .is_some()
}

fn field(value: impl Into<String>) -> Tok {
    Tok::String {
        value: value.into(),
        kind: StringKind::FString,
        triple_quoted: false,
    }
}

#[test]
fn ordinary_fields_fit_with_nested_and_debug_formatting() {
    assert!(accepted([
        field("{{items}} {row!r} {count=:05}"),
        Tok::Newline,
        field("{amount:{width}.{precision}f}"),
        Tok::Newline,
        field("{returncode}: {error}"),
    ]));
}

#[test]
fn field_depth_is_charged_even_when_lookups_appear_flat() {
    let members = ".real".repeat(80);
    assert!(!accepted([field(format!("{{{{value{members}}}}}"))]));
}

#[test]
fn a_format_specification_cannot_hide_a_chain_of_calls() {
    let calls = "()".repeat(80);
    assert!(!accepted([field(format!("{{value:{{width{calls}}}}}"))]));
}

#[test]
fn separators_do_not_evade_the_integer_size_limit() {
    let number = "1_".repeat(5000);
    assert!(!bounded_numbers(&format!("{number}7")));
}

#[test]
fn a_radix_literal_cannot_evade_the_integer_size_limit() {
    assert!(!bounded_numbers(&format!("0x{}", "f".repeat(5000))));
}

#[test]
fn a_flat_operator_chain_cannot_build_a_deep_recursive_tree() {
    assert!(!accepted(std::iter::repeat_n(Tok::Plus, 80)));
}

#[test]
fn successive_calls_are_bounded_even_when_delimiters_close_immediately() {
    assert!(!accepted(
        std::iter::repeat_n([Tok::Lpar, Tok::Rpar], 80).flatten()
    ));
}

#[test]
fn a_long_conditional_chain_is_nested_despite_flat_indentation() {
    assert!(!accepted([Tok::If, Tok::Newline].into_iter().chain(
        std::iter::repeat_n([Tok::Elif, Tok::Newline], 64).flatten()
    )));
}

#[test]
fn independent_statements_have_independent_limits() {
    assert!(accepted(
        std::iter::repeat_n([Tok::If, Tok::Newline, Tok::Elif, Tok::Newline], 80).flatten()
    ));
}

#[test]
fn a_dense_file_has_a_total_lexical_work_limit() {
    assert!(!accepted(
        std::iter::repeat_n([Tok::Pass, Tok::Newline], 18000).flatten()
    ));
}

#[test]
fn a_flat_sequence_inside_a_field_shares_the_statement_limit() {
    let separators = "1,".repeat(256);
    assert!(!accepted([field(format!("{{[{separators}]}}"))]));
}

#[test]
fn keyword_operators_in_nested_fields_count_toward_the_tree_depth() {
    let words = "not ".repeat(80);
    assert!(!accepted([field(format!("{{{words}flag}}"))]));
}
