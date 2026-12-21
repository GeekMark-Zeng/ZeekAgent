//! Versioned source and policy identifiers shared by execution and replay.
//! Distinct private trees with identical file bytes are not interchangeable.
use super::{CopyTarget, Lease};
use serde_json::json;
use zeekagent_security::FileScope;
use zeekagent_verification::digest;

pub fn capture(
    target: &CopyTarget,
    policy: &FileScope,
    private: Option<(&str, &FileScope)>,
) -> String {
    digest(&json!([
        "native-capture/1",
        target.root_identity,
        target.settings,
        policy,
        private
    ]))
}

pub fn policy(
    target: &CopyTarget,
    base: &FileScope,
    private: Option<(&str, &FileScope)>,
    owner: &Lease,
) -> String {
    digest(&json!([
        "native-policy/2",
        target.permission,
        target.permission_revision,
        base,
        private,
        owner.configuration["execution_mode"],
        owner.run["execution_limit"],
        owner.configuration["limits"],
        owner.configuration["verification_policy"]
    ]))
}
