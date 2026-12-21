use zeekagent_memory::{cosine, explicit_preference, fingerprint, retrieval_expression};

#[test]
fn offsets_round_trip_against_the_unmodified_instruction() {
    for instruction in [
        "  /REMEMBER: keep names ",
        "Remember my coordination preference: keep names",
        " Please remember for future coordination, keep names ",
        "\u{8bf7}\u{8bb0}\u{4f4f}\u{6211}\u{7684}\u{534f}\u{8c03}\u{504f}\u{597d}\u{ff1a}keep names",
    ] {
        let item = explicit_preference(instruction).unwrap();
        assert_eq!(item.content, "keep names");
        assert_eq!(
            instruction
                .chars()
                .skip(item.start)
                .take(item.end - item.start)
                .collect::<String>(),
            item.content
        );
    }
}

#[test]
fn examples_and_temporary_requirements_are_not_preferences() {
    for text in [
        "Please remember this",
        "/remember",
        "An example: /remember this",
        "/remember multiline\nfollow-up",
        "\"/remember my choice\"",
        "/remembered something",
    ] {
        assert!(explicit_preference(text).is_none());
    }
}

#[test]
fn suppressions_are_casefolded_and_unicode_normalized() {
    assert_eq!(
        fingerprint("Stra\u{df}e\t\u{ff21}"),
        fingerprint("  STRASSE  A ")
    );
    assert_ne!(fingerprint("project-A"), fingerprint("project-B"));
}

#[test]
fn a_generic_term_cannot_recall_private_coordination_history() {
    let terms = vec!["the".into(), "for".into(), "a".into()];
    assert_eq!(retrieval_expression(&terms, true, false), None);
    let named = vec!["the".into(), "release".into(), "A\"B".into()];
    assert_eq!(
        retrieval_expression(&named, true, false).as_deref(),
        Some("\"release\" OR \"A\"\"B\"")
    );
}

#[test]
fn cosine_scores_are_stable_for_large_vectors_and_reject_invalid_dimensions() {
    assert_eq!(cosine(&[1e300, 0.0], &[1e-250, 0.0]), Ok(1.0));
    assert_eq!(cosine(&[1.0, 0.0], &[-1.0, 0.0]), Ok(-1.0));
    assert!(cosine(&[0.0], &[0.0]).is_err());
    assert!(cosine(&[1.0], &[1.0, 2.0]).is_err());
    assert!(cosine(&[f64::NAN], &[1.0]).is_err());
}
