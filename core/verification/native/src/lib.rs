//! Pure evidence and decision rules. No model, process, filesystem or database access.
#![forbid(unsafe_code)]

mod advice;
pub use advice::{FileAdvice, Probe, TestGroups, python_advice};
mod assessment;
mod browser;
mod cli;
mod command;
mod contract;
mod decision;
mod inspection;
mod javascript;
pub use javascript::javascript_probes;
mod markdown;
pub use markdown::issue_description;
mod measurement;
mod readiness;
mod receipts;
mod references;
mod regression;
mod removals;
pub use regression::TestChange;
pub use removals::PROJECT_CHECK_PREFIX;
mod report;
pub use references::AssertionCatalog;
mod requirements;
pub use assessment::{
    Assessment, CoverageReview, Issue, Item, ProjectCommand, Status, Witness, assess,
    assess_explicit, replay_coverage,
};
pub use browser::BrowserProof;
pub use command::{
    LaunchBinding, NamedTest, TestIndex, launch_reference, module_shadows, passing_unittests,
};
pub use contract::*;
pub use decision::{
    Attempt, Decision, Next, ReviewHistory, SharedCheck, TestSupplement, decide_review,
    shared_check,
};
pub use inspection::{Citation, SourceQuote, locate_quote};
pub use measurement::{
    Measurement, benchmark_name, collected_script, named_measurement, reuse_measurement,
};
pub use readiness::{
    MissingEvidence, ReadinessEntry, ReadinessGap, missing_evidence, missing_transition,
    suite_language,
};
pub use report::{SourceBinding, citation_patch, parse_submission, submission_schema};
pub use requirements::{Requirements, portions, substantive};
