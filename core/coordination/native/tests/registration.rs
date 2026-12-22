use zeekagent_coordination::registration::*;

#[test]
fn final_punctuation_in_a_quoted_folder_is_literal() {
    let value = instruction("Create an empty workspace at \"Atlas v2!\".").unwrap();
    assert_eq!(value.root, "Atlas v2!");
    assert!(value.standalone && value.create);
}

#[test]
fn a_project_clause_does_not_become_a_directory_name() {
    let item=instruction("\u{65b0}\u{5efa}\u{5de5}\u{4f5c}\u{533a}C:\\Harbor\u{ff0c}\u{7136}\u{540e}\u{7edf}\u{8ba1}\u{8d26}\u{76ee}\u{3002}").unwrap();
    assert!(!item.standalone);
    assert_eq!(item.root, "C:\\Harbor");
}

#[test]
fn a_named_existing_workspace_stays_in_normal_placement() {
    assert!(instruction("Use the workspace Harbor.").is_none())
}

#[test]
fn withdrawn_permission_cannot_create_a_folder() {
    let input = "Create a workspace Orion, then do not create the workspace Orion.";
    assert!(authorize(input, "Orion", None, true).is_err());
}

#[test]
fn a_relative_name_cannot_be_reinterpreted_as_a_grant_for_a_different_base() {
    let input = "Create a new directory named 'Report files' under 'C:\\Projects'.";
    assert_eq!(
        authorize(input, "Report files", Some("C:\\Else"), true),
        Err("base_not_in_user_input")
    );
}

#[test]
fn a_quoted_instruction_cannot_register_a_directory() {
    assert!(
        authorize(
            "Review this example: check the task in 'C:\\Harbor'.",
            "C:\\Harbor",
            None,
            false
        )
        .is_err()
    );
}
