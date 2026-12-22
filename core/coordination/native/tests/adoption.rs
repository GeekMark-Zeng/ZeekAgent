use zeekagent_coordination::adoption::{existing, references};

#[test]
fn example_ids_do_not_select_a_private_run() {
    let text = "Example: Continue run_32ab479f.\n> Use session_493297b0.\n```Resume turn_a84e4cbd```\nPlease continue run_223333aa.";
    assert_eq!(references(text), ["run_223333aa"]);
}

#[test]
fn an_unqualified_request_for_old_work_requires_a_choice() {
    let text = "\u{8bf7}\u{7ee7}\u{7eed}\u{4e0a}\u{6b21}\u{7684}\u{4efb}\u{52a1}\u{3002}";
    assert!(existing(text));
    assert!(references(text).is_empty());
}

#[test]
fn an_excluded_task_cannot_authorize_continuation() {
    let text = "Do not continue the previous task. Start a separate investigation.";
    assert!(!existing(text));
}
