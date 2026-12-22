use zeekagent_coordination::contribution;

fn members(header: &str) -> Option<String> {
    contribution(
        &format!("{header}\nalpha: build a client.\nbeta: test a server."),
        header,
        &["alpha", "beta"],
    )
}

#[test]
fn only_the_explicit_cohort_quantifiers_are_projected() {
    assert_eq!(
        members("Build these two offline projects, one task per workspace. Run 50 tests.")
            .as_deref(),
        Some("Build this offline project, one task for this workspace. Run 50 tests.")
    );
}
#[test]
fn quantifier_mismatch_cannot_shrink_a_duty() {
    assert_eq!(
        members("Build these three offline projects, one task per project."),
        None
    );
}
#[test]
fn a_count_per_recipient_is_not_a_cohort_count() {
    assert_eq!(
        members("Build at least two projects, one ticket per workspace."),
        None
    );
}
#[test]
fn quoted_examples_do_not_authorize_local_work() {
    assert_eq!(
        members("Build this sample: \"one task per workspace\"."),
        None
    );
}
#[test]
fn a_chinese_batch_preserves_the_user_constraints() {
    let header = "\u{8bf7}\u{5f00}\u{53d1}\u{4ee5}\u{4e0b}\u{4e24}\u{4e2a}\u{9879}\u{76ee}\u{ff0c}\u{6bcf}\u{7ec4}\u{4e00}\u{5f20}\u{5de5}\u{5355}\u{3002} Run 10000 checks.";
    let expected = "\u{8bf7}\u{5f00}\u{53d1}\u{8fd9}\u{4e2a}\u{9879}\u{76ee}\u{ff0c}\u{672c}\u{5de5}\u{4f5c}\u{533a}\u{4e00}\u{5f20}\u{5de5}\u{5355}\u{3002} Run 10000 checks.";
    assert_eq!(members(header).as_deref(), Some(expected));
}
