//! Resolve fixed instruction files for this invocation only. Nothing is
//! loaded from user prose or shell output. Recursive removals reuse their
//! own complete manifest, so ordinary turns never walk an entire tree.
use super::*;
use std::collections::BTreeSet;
use zeekagent_model_api::{Content, Message};
use zeekagent_storage::context::instructions::{Documents, Instructions, Seen};

const NAME: &str = "AGENTS.md";
const PATH_LIMIT: usize = 4 * 1024 * 1024;
#[derive(Default)]
struct Paths {
    names: BTreeSet<(usize, String)>,
    bytes: usize,
}

enum Input {
    Live(Box<(execution::CopyTarget, FileScope, FileScope)>),
    Private(delegations::PrivateInstructions),
}

impl Paths {
    fn include(&mut self, path: &str, directory: bool) {
        if path == "."
            || path.chars().count() > 4096
            || path.contains(['\\', ':', '\0'])
            || path.split('/').any(|s| {
                s.is_empty()
                    || s == "."
                    || s == ".."
                    || s.ends_with([' ', '.'])
                    || s.eq_ignore_ascii_case(".git")
                    || s.eq_ignore_ascii_case(".zeek")
            })
        {
            return;
        }
        let mut prefix = String::new();
        let mut parts = path.split('/').peekable();
        let mut depth = 0;
        while let Some(segment) = parts.next() {
            if !directory && parts.peek().is_none() {
                break;
            }
            depth += 1;
            prefix.push_str(segment);
            prefix.push('/');
            if self.bytes > PATH_LIMIT {
                break;
            }
            if self.names.insert((depth, format!("{prefix}{NAME}"))) {
                self.bytes += prefix.len() + NAME.len();
            }
        }
    }

    fn files(&self) -> Result<impl Iterator<Item = &str>> {
        if self.bytes > PATH_LIMIT {
            return Err(Error::new(
                413,
                "payload_too_large",
                "Too many instruction paths.",
            ));
        }
        Ok(std::iter::once(NAME).chain(self.names.iter().map(|(_, s)| s.as_str())))
    }

    fn observe(&mut self, messages: &[Message]) {
        let mut active = &[][..];
        for message in messages {
            match message {
                Message::Assistant { calls, .. } => active = calls,
                Message::Tool {
                    call_id,
                    content,
                    failed: false,
                } => {
                    let Some(call) = active.iter().find(|c| &c.call_id == call_id) else {
                        continue;
                    };
                    let name = call.name.as_str();
                    if name == "read"
                        && let Some(folder) =
                            call.arguments.get("directory").and_then(Value::as_str)
                    {
                        self.include(folder, true);
                        continue;
                    }
                    if matches!(name, "run_shell" | "run") {
                        for path in call
                            .arguments
                            .get("write_paths")
                            .and_then(Value::as_array)
                            .into_iter()
                            .flatten()
                            .filter_map(Value::as_str)
                        {
                            self.include(path, false);
                        }
                        continue;
                    }
                    if !matches!(
                        name,
                        "read_file"
                            | "list_directory"
                            | "write_file"
                            | "edit_file"
                            | "delete_file"
                            | "delete_directory"
                            | "read"
                            | "write"
                            | "edit"
                    ) {
                        continue;
                    }
                    let Some(path) = call.arguments.get("path").and_then(Value::as_str) else {
                        continue;
                    };
                    self.include(path, matches!(name, "list_directory" | "delete_directory"));
                    if matches!(name, "write_file" | "write")
                        && let Some(source) =
                            call.arguments.get("source_path").and_then(Value::as_str)
                    {
                        self.include(source, false);
                    }
                    if name == "delete_directory"
                        && let Some(Content::Text(value)) = content.first()
                        && let Ok(value) = serde_json::from_str::<Value>(value)
                        && value["status"] == "instructions_required"
                    {
                        let prefix = format!("{path}/");
                        for entry in value["sources"]
                            .as_array()
                            .into_iter()
                            .flatten()
                            .filter_map(Value::as_str)
                        {
                            if entry.starts_with(&prefix) && entry.ends_with("/AGENTS.md") {
                                self.include(entry, false);
                            }
                        }
                    }
                }
                _ => {}
            }
        }
    }

    fn load(
        self,
        profile: &std::path::Path,
        seen: &Seen,
        files: &native::Files,
        scope: &FileScope,
    ) -> Result<Documents> {
        let mut docs = Documents::globals(profile, seen)?;
        for name in self.files()? {
            if scope.readable(name) {
                let bytes = files.instruction(name).map_err(|_| {
                    denied("Cannot read AGENTS.md safely. Check its location, links and size.")
                })?;
                docs.workspace(seen, name, bytes)?;
            }
        }
        Ok(docs)
    }
}

impl Runs {
    async fn seen_instructions(&self, owner: Arc<Lease>, invocation: &str) -> Result<Seen> {
        let actor = invocation.to_string();
        self.store
            .read(move |db| Seen::read(db, &owner, &actor))
            .await
    }

    pub(in crate::runtime) async fn instructions<'a>(
        &self,
        owner: Arc<Lease>,
        invocation: &str,
        exchanges: impl Iterator<Item = &'a [Message]> + Send,
    ) -> Result<Instructions> {
        let mut paths = Paths::default();
        for messages in exchanges {
            paths.observe(messages);
        }
        let store = self.store.clone();
        let req = call(&store, "selectInstructionSources");
        let actor = invocation.to_owned();
        let (seen, paths, input) = store
            .read(move |db| {
                let seen = Seen::read(db, &owner, &actor)?;
                let select = || {
                    if owner.workspace_id.is_none() || owner.working_copy_id.is_none() {
                        return Ok(None);
                    }
                    let config = execution::capture_target(
                        db,
                        &req,
                        Owner::Run(&owner),
                        CaptureStage::Current,
                    )?;
                    let policy = mandate(db, &owner)?;
                    if delegations::candidate_task_id(db, &actor)?.is_some() {
                        let names = paths.files()?.map(String::from).collect();
                        let scoped = delegations::PrivateInstructions::select(
                            db, &req, &owner, &actor, names,
                        )?;
                        return Ok(Some(Input::Private(scoped)));
                    }
                    let scope = delegations::guard(db, &owner, &actor, "read_file")?;
                    Ok(Some(Input::Live(Box::new((config, scope, policy)))))
                };
                let input: Result<Option<Input>> = select();
                let input = match input {
                    Err(e) if e.status == 403 => None,
                    other => other?,
                };
                Ok((seen, paths, input))
            })
            .await?;
        tokio::task::spawn_blocking(move || {
            let profile = store.directory();
            let docs = match input {
                Some(Input::Private(source)) => {
                    let mut docs = Documents::globals(profile, &seen)?;
                    source.visit(profile, |path, bytes| docs.workspace(&seen, path, bytes))?;
                    docs
                }
                Some(Input::Live(target)) => {
                    let (config, scope, policy) = *target;
                    let target = Target::open(&store, config, scope, policy, None)?;
                    let files = target
                        .tree
                        .files()
                        .map_err(|_| denied("Cannot verify the project instruction root."))?;
                    paths.load(profile, &seen, &files, &target.tree.scope)?
                }
                None => Documents::globals(profile, &seen)?,
            };
            docs.prepare(profile)
        })
        .await
        .map_err(|_| Error::unavailable())?
    }

    /// Compare the live rules only against bytes observed by this actor.
    /// Defer before authority acquisition and keep contents out of history.
    pub(super) async fn instruction_gate(
        &self,
        job: &Job,
        target: &Target,
        request: &Request,
        descendants: Option<&native::SnapshotManifest>,
    ) -> Result<Option<Observation>> {
        let name = request.name.as_str();
        let mut paths = Paths::default();
        let scope = &target.tree.scope;
        let path = request.arguments["path"].as_str().ok_or_else(invalid)?;
        let effect = match name {
            "delete_file" | "delete_directory" => native::FileEffect::Delete,
            "write_file" if request.arguments["expected_digest"].is_null() => {
                native::FileEffect::Create
            }
            _ => native::FileEffect::Write,
        };
        if !scope.writable(path, effect, descendants.is_some()) {
            return Ok(None);
        }
        if name == "write_file"
            && let Some(source) = request.arguments["source_path"].as_str()
        {
            if !scope.readable(source) {
                return Err(denied("The copy source is outside the current read scope."));
            }
            paths.include(source, false);
        }
        paths.include(path, descendants.is_some());
        if let Some(manifest) = descendants {
            let prefix = format!("{path}/");
            for file in &manifest.files {
                if file.path.starts_with(&prefix)
                    && file
                        .path
                        .rsplit('/')
                        .next()
                        .is_some_and(|s| s.eq_ignore_ascii_case(NAME))
                {
                    paths.include(&file.path, false);
                }
            }
        }
        self.compare_instructions(job, target, name, paths).await
    }

    pub(super) async fn command_instruction_gate(
        &self,
        job: &Job,
        target: &Target,
        arguments: &Value,
    ) -> Result<Option<Observation>> {
        let mut paths = Paths::default();
        for path in arguments["write_paths"].as_array().ok_or_else(invalid)? {
            paths.include(path.as_str().ok_or_else(invalid)?, false);
        }
        self.compare_instructions(job, target, "run_shell", paths)
            .await
    }

    async fn compare_instructions(
        &self,
        job: &Job,
        target: &Target,
        name: &str,
        paths: Paths,
    ) -> Result<Option<Observation>> {
        let files = target
            .tree
            .files()
            .map_err(|_| denied("Cannot verify the project instruction root."))?;
        let scope = target.tree.scope.clone();
        let seen = self
            .seen_instructions(job.owner.clone(), &job.invocation)
            .await?;
        let profile = self.store.directory().to_owned();
        let docs = tokio::task::spawn_blocking(move || paths.load(&profile, &seen, &files, &scope))
            .await
            .map_err(|_| Error::unavailable())??;
        Ok(docs.changed().then(|| {
            Observation::success(name, json!({
                "status":"instructions_required", "changed":false,
                "sources":docs.workspace_sources(),
                "message":"No files changed. Review the newly applicable AGENTS.md instructions before retrying."
            }))
        }))
    }
}
