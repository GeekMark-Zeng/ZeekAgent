//! Bind CLI evidence to the original instruction and the captured change set.
use zeekagent_verification::Requirements;

fn entry(text: &str, changed: &[&str]) -> Option<String> {
    let mut requirements = Requirements::for_turn("message", text, "workspace", true).unwrap();
    requirements.select_entry(&changed.iter().map(|path| (*path).to_owned()).collect());
    requirements.cli_entry
}

#[test]
fn an_explicit_node_command_selects_the_product_among_test_and_measurement_scripts() {
    let stock: serde_json::Value =
        serde_json::from_str(include_str!("../../../../evals/scenarios/stock.json")).unwrap();
    assert_eq!(
        entry(
            stock["prompt"].as_str().unwrap(),
            &["bench.mjs", "test.mjs", "stock.mjs", "README.md"]
        )
        .as_deref(),
        Some("stock.mjs")
    );
    for task in [
        "Build the app. Command: node export.cjs <file>.",
        "The command is `node export.cjs <input>`. Run node --test test.mjs.",
        "CLI: node ./export.cjs <record>.",
    ] {
        assert_eq!(
            entry(task, &["export.cjs", "lib.mjs", "test.mjs"]).as_deref(),
            Some("export.cjs")
        );
    }
}

#[test]
fn an_incidental_or_conflicting_node_command_cannot_nominate_a_product() {
    for task in [
        "Check node helpers.mjs during development.",
        "Command: node --test helpers.mjs.",
        "Command: node helpers.mjs.bak.",
        "Command: node ../helpers.mjs.",
        "Test command: node test.mjs.",
        "Benchmark command: node bench.mjs.",
        "Command: node helpers.mjs. Command: node worker.mjs.",
        "Command: node helpers.mjs. Build a browser UI too.",
    ] {
        assert_eq!(
            entry(task, &["helpers.mjs", "test.mjs", "bench.mjs"]),
            None,
            "{task}"
        );
    }
}

#[test]
fn a_runtime_label_is_not_an_entry_and_a_test_prefix_cannot_select_a_product() {
    for task in [
        "Build a CLI in Node.js.",
        "Build a Node.js CLI.",
        "Build a Node CLI.",
    ] {
        assert_eq!(
            entry(task, &["ledger.mjs", "test-replay.mjs"]).as_deref(),
            Some("ledger.mjs"),
            "{task}"
        );
    }
    assert_eq!(
        entry("Build a CLI named node.js.", &["helper.js"]).as_deref(),
        Some("node.js")
    );
}

#[test]
fn selecting_an_entry_cannot_substitute_an_unrequested_runtime() {
    for (task, file) in [
        ("Build a Python CLI.", "store.mjs"),
        ("Build a Node CLI.", "store.py"),
        ("Build a Node.js CLI.", "store.py"),
    ] {
        assert_eq!(entry(task, &[file]), None, "{task}");
    }
}

#[test]
fn unbound_unicode_script_mentions_are_not_silently_replaced_by_a_helper() {
    for ext in ["py", "mjs", "js", "cjs"] {
        let task = format!("Build a CLI. The target is \u{8ba2}\u{5355}.{ext}.");
        assert_eq!(entry(&task, &["helper.mjs"]), None, "{task}");
    }
}

#[test]
fn one_package_main_owns_the_cli_even_when_the_logic_is_split_across_modules() {
    let files = [
        "pkg/__init__.py",
        "pkg/__main__.py",
        "pkg/cli.py",
        "pkg/storage/ledger.py",
        "pkg/tests/test_restart.py",
    ];
    assert_eq!(
        entry("Build a CLI and check state after a restart.", &files).as_deref(),
        Some("pkg/__main__.py")
    );
}

#[test]
fn a_package_entry_cannot_claim_another_python_project_or_a_second_main() {
    for other in [
        "pkg-old/tool.py",
        "other/cli.py",
        "other/__init__.py",
        "pkg/sub/__main__.py",
    ] {
        let files = ["pkg/__main__.py", "pkg/logic.py", other];
        assert_eq!(entry("Build a CLI.", &files), None, "{other}");
    }
}

#[test]
fn an_unnamed_cli_ignores_test_sources_outside_the_product_tree() {
    let files = [
        "ledger/booking.py",
        "test_booking.py",
        "tests.py",
        "specs/client.py",
        "e2e/recovery.py",
        "ledger/validation_spec.py",
    ];
    assert_eq!(
        entry(
            "\u{4ea4}\u{4ed8}\u{547d}\u{4ee4}\u{884c}\u{7a0b}\u{5e8f}",
            &files
        )
        .as_deref(),
        Some("ledger/booking.py")
    );
}

#[test]
fn browser_work_cannot_be_certified_as_a_python_only_cli() {
    assert_eq!(entry("Build a CLI and a browser UI.", &["book.py"]), None);
    for page in ["web/index.html", "web/page.tsx", "web/controls.Vue"] {
        assert_eq!(entry("Build a CLI.", &["book.py", page]), None, "{page}");
    }
}

#[test]
fn a_named_existing_cli_is_not_replaced_by_the_only_changed_helper() {
    for task in [
        "Check the inventory CLI journal.py after restart.",
        "Test the command-line program named 'journal.py' again.",
        "Test the command line utility in journal.py after a restart.",
    ] {
        assert_eq!(
            entry(task, &["ledger.py", "test_journal.py"]).as_deref(),
            Some("journal.py"),
            "{task}"
        );
    }
}

#[test]
fn a_named_or_excluded_cli_never_defaults_to_an_unrelated_script() {
    for task in [
        "Test the Python CLI called inventory.",
        "Build a library with no Python CLI.",
        "Implement a library without a command-line program.",
    ] {
        assert_eq!(entry(task, &["helper.py"]), None, "{task}");
    }
}

#[test]
fn a_changed_script_cannot_replace_an_explicit_python_module() {
    for command in [
        "py -m shop",
        "py.exe -3.12 -B -m shop.orders",
        "python -X utf8 -m shop",
    ] {
        let task =
            format!("Test the Python CLI invoked by {command} and verify state after a restart.");
        for changed in [
            &["helper.py", "test_helper.py"],
            &["pkg/__main__.py", "pkg/store.py"],
        ] {
            assert_eq!(entry(&task, changed), None, "{command}");
        }
    }
}

#[test]
fn explicit_entry_paths_are_preserved_even_when_only_tests_change() {
    let task = "Test the Python CLI in store/checkout.py after restart.";
    let files = ["other/checkout.py", "store/test_checkout.py"];
    assert_eq!(entry(task, &files).as_deref(), Some("store/checkout.py"));
}

#[test]
fn an_invalid_location_never_falls_back_to_a_bare_local_filename() {
    for target in [
        "../checkout.py",
        "store/../checkout.py",
        "/checkout.py",
        "store/__init__.py",
    ] {
        let task = format!("Test the Python CLI in {target} after restart.");
        assert_eq!(entry(&task, &["checkout.py"]), None, "{task}");
    }
}

#[test]
fn helper_modules_do_not_replace_the_business_program() {
    for tool in ["unittest", "compileall", "py_compile", "pytest"] {
        let text = format!("Build a CLI named book.py. Run python -m {tool}.");
        assert_eq!(
            entry(&text, &["book.py"]).as_deref(),
            Some("book.py"),
            "{tool}"
        );
    }
}

#[test]
fn supplementary_measurements_do_not_choose_a_program_for_an_existing_project() {
    for extra in ["benchmark.py", "tmp_helper.py", "probe.py"] {
        let task = "Test the existing Python CLI after restart.";
        assert_eq!(entry(task, &[extra, "test_store.py"]), None, "{extra}");
    }
}

#[test]
fn a_test_runner_does_not_override_the_static_cli_assignment() {
    let task = "Build the CLI and run python -B -m unittest.";
    assert_eq!(entry(task, &["order.py"]).as_deref(), Some("order.py"));
}

#[test]
fn multiple_named_entries_cannot_be_resolved_by_a_single_changed_file() {
    assert_eq!(
        entry("Run CLI book.py and CLI cancel.py together.", &["book.py"]),
        None
    );
}

#[test]
fn an_incidental_python_reference_is_not_an_implicit_cli_assignment() {
    for task in [
        "Build a CLI to run scripts/other.py.",
        "Run helpers.py while checking the CLI.",
        "Build a CLI from the contents of book.py.bak.",
    ] {
        assert_eq!(entry(task, &["book.py"]), None, "{task}");
    }
}

#[test]
fn an_ambiguous_or_non_executable_change_does_not_define_an_entry() {
    for paths in [
        &["book.py", "logic.py"][..],
        &["pkg/__init__.py"],
        &["test_cli.py"],
    ] {
        assert_eq!(entry("Build a CLI.", paths), None);
    }
    assert_eq!(entry("Build a scheduler.", &["book.py"]), None);
}

#[test]
fn a_test_or_package_initializer_cannot_become_the_cli_by_name() {
    for name in ["test_booking.py", "__init__.py"] {
        let text = format!("Build the CLI {name} for inventory.");
        assert_eq!(entry(&text, &[name]), None);
    }
}

#[test]
fn a_named_entry_does_not_start_an_execution_requirement() {
    let mut requirements =
        Requirements::for_turn("message", "Describe CLI book.py only.", "workspace", false)
            .unwrap();
    requirements.select_entry(&["book.py".to_owned()].into());
    assert_eq!(requirements.cli_entry, None);
    assert!(!requirements.requires_process);
}

#[test]
fn a_frozen_entry_survives_additional_changes_during_repair() {
    let mut requirements =
        Requirements::for_turn("message", "Build a Python CLI.", "workspace", true).unwrap();
    requirements.select_entry(&["pkg/book.py".to_owned()].into());
    requirements.select_entry(&["pkg/other.py".to_owned()].into());
    assert_eq!(requirements.cli_entry.as_deref(), Some("pkg/book.py"));
}

#[test]
fn a_sentence_terminator_does_not_hide_an_explicit_entry() {
    for text in [
        "Build a CLI in book.py. Verify state after restart.",
        "Build a command-line utility named book.py.",
        "\u{4ea4}\u{4ed8}\u{547d}\u{4ee4}\u{884c}\u{7a0b}\u{5e8f} book.py\u{3002}",
    ] {
        assert_eq!(
            entry(text, &["book.py", "logic.py"]).as_deref(),
            Some("book.py"),
            "{text}"
        );
    }
}

#[test]
fn a_python_extension_inside_a_longer_name_or_a_directory_is_not_an_entry() {
    for suffix in [".bak", "/run.py", "\\run.py", "-backup", "_copy"] {
        let text = format!("Build a CLI in book.py{suffix}. Verify state after restart.");
        assert_eq!(entry(&text, &["book.py"]), None, "{suffix}");
    }
}

#[test]
fn a_browser_named_python_file_is_not_an_interface_request() {
    for text in [
        "Build a CLI named browser.py for bookmarks. Verify state after restart.",
        "Build a CLI in 'browser.py' for bookmarks.",
        concat!(
            "\u{547d}\u{4ee4}\u{884c}\u{5de5}\u{5177}\u{547d}\u{540d}\u{4e3a}",
            " browser.py\u{3002}"
        ),
    ] {
        assert_eq!(
            entry(text, &["browser.py"]).as_deref(),
            Some("browser.py"),
            "{text}"
        );
    }
}

#[test]
fn a_quoted_chinese_script_name_can_contain_interface_words() {
    let task = concat!(
        "\u{547d}\u{4ee4}\u{884c}\u{5de5}\u{5177}\u{540d}\u{4e3a}",
        "\u{201c}\u{6d4f}\u{89c8}\u{5668}.py\u{201d}\u{3002}"
    );
    let script = "pkg/\u{6d4f}\u{89c8}\u{5668}.py";
    assert_eq!(entry(task, &[script]).as_deref(), Some(script));
}

#[test]
fn explicitly_excluded_interfaces_leave_cli_launch_checks_in_force() {
    for text in [
        "Build a CLI named book.py for orders. Do not add a browser UI. Verify it after restart.",
        "Build a CLI without a browser UI.",
        "Build a CLI. No web UI is required.",
        "Build a CLI. The browser UI is not required.",
        "Build a CLI. Do not add an index.html page.",
        concat!(
            "\u{5b9e}\u{73b0}\u{547d}\u{4ee4}\u{884c}\u{7a0b}\u{5e8f}\u{ff0c}",
            "\u{4e0d}\u{8981}\u{6dfb}\u{52a0}\u{6d4f}\u{89c8}\u{5668}\u{754c}\u{9762}\u{3002}"
        ),
        "\u{547d}\u{4ee4}\u{884c}\u{7a0b}\u{5e8f}\u{ff0c}\u{65e0}\u{9700}\u{7f51}\u{9875}\u{3002}",
    ] {
        assert_eq!(
            entry(text, &["book.py"]).as_deref(),
            Some("book.py"),
            "{text}"
        );
    }
}

#[test]
fn a_real_ui_request_or_file_still_blocks_cli_substitution() {
    for text in [
        "Build a CLI named browser.py and verify it in the browser.",
        "Build a CLI. Do not skip browser verification.",
        "Build a CLI without a browser UI, but add a desktop UI.",
        "Build a CLI named book.py. Create index.html as well.",
        "\u{547d}\u{4ee4}\u{884c}\u{548c}\u{7f51}\u{9875}\u{90fd}\u{8981}\u{3002}",
    ] {
        assert_eq!(entry(text, &["browser.py"]), None, "{text}");
    }
    assert_eq!(
        entry(
            "Build a CLI without a browser UI.",
            &["book.py", "page.html"]
        ),
        None
    );
}

#[test]
fn a_unique_named_script_keeps_its_actual_package_path() {
    let text = "Build a CLI named book.py for inventory.";
    assert_eq!(
        entry(text, &["pkg/book.py", "pkg/logic.py"]).as_deref(),
        Some("pkg/book.py")
    );
}

#[test]
fn a_basename_cannot_choose_between_packages_or_promote_a_test_script() {
    let text = "Build a CLI named book.py for inventory.";
    for files in [
        &["one/book.py", "two/book.py"][..],
        &["book.py", "one/book.py"],
        &["tests/book.py"],
    ] {
        assert_eq!(entry(text, files), None, "{files:?}");
    }
}
