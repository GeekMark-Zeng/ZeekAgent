//! The change view and the execution adapter share the same Git broker.
pub use zeekagent_sandbox::git::{Output, read, watch_roots};

use crate::{AuthorizedAction, Journal, ProposedAction, Result, StopToken, Worktree};
use serde_json::Value;
use zeekagent_sandbox::git::Tree;

pub struct Prepared(zeekagent_sandbox::git::Prepared);

fn scoped(tree: &Worktree) -> Tree<'_> {
    Tree {
        workspace: &tree.workspace_id,
        root: &tree.root,
        identity: tree.identity,
        denied: &tree.denied,
        scope: &tree.scope,
    }
}

pub fn prepare(tree: &Worktree, tool: &str, args: &Value) -> Result<Prepared> {
    if matches!(tool, "git_pull" | "git_push" | "git_commit") {
        return Err(crate::Error::FileScope);
    }
    scoped(tree).proposal(tool, args).map(Prepared)
}

pub fn prepare_commit(tree: &Worktree, args: &Value, paths: &[String]) -> Result<Prepared> {
    scoped(tree)
        .commit(args, Some(paths), None, None)
        .map(Prepared)
}

pub fn prepare_remote_head(tree: &Worktree, tool: &str, args: &Value) -> Result<Prepared> {
    if !matches!(tool, "git_pull" | "git_push") {
        return Err(crate::Error::FileScope);
    }
    scoped(tree).proposal(tool, args).map(Prepared)
}

pub fn prepare_sync(
    tree: &Worktree,
    tool: &str,
    args: &Value,
    expected_remote_head: &str,
) -> Result<Prepared> {
    scoped(tree)
        .sync(tool, args, expected_remote_head, None)
        .map(Prepared)
}

impl Prepared {
    pub fn action(&self) -> &ProposedAction {
        self.0.action()
    }
    pub fn target(&self) -> Value {
        self.0.target()
    }
    pub fn execute(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        journal: &impl Journal,
    ) -> Result<Value> {
        self.0.execute(grant, stop, || journal.authority())
    }
}
