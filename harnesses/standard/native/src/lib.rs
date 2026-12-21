//! Standard planning selects concrete tool names. The catalog is always
//! intersected with the current service and task authorization.
#![forbid(unsafe_code)]

use std::collections::BTreeSet;
use zeekagent_tools::{Mode, Surface};

pub const SYSTEM: &str =
    include_str!("../../../../resources/prompts/standard-system.txt").trim_ascii_end();

pub fn surface(available: BTreeSet<String>, loaded: &BTreeSet<String>) -> Surface {
    let mut selected = loaded.clone();
    if available.contains("report_to_coordinator") {
        selected.extend(
            [
                "report_to_coordinator",
                "run_browser",
                "submit_verification",
            ]
            .map(String::from),
        );
    }
    selected.extend(
        [
            "read_file",
            "list_directory",
            "search_files",
            "search_content",
            "write_file",
            "edit_file",
            "run_validation",
            "search_tools",
            "ask_user",
            "read_artifact",
            "manage_context",
        ]
        .into_iter()
        .map(String::from),
    );
    selected.extend(
        zeekagent_tools::COORDINATION
            .iter()
            .copied()
            .map(String::from),
    );
    Surface::new(Mode::Standard, available, selected)
}
