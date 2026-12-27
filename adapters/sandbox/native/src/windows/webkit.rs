//! A fixed entry in the installed SDK, never a workspace-selected command.
//! Only pinned dependencies are readable. Playwright's sibling utilities,
//! extra modules and the service installation itself are not mounted.
use super::{
    Access, BrowserService, CommandRequest, Effect, Error, FrozenInputs, Image, ImageSource, Pins,
    PreparedStdio, Result, Sandbox, host::ScriptTool, paths,
};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, io, path::Path, time::Duration};
use zeekagent_security::{ProposedAction, Targets};

macro_rules! sdk {
    ($name:literal) => {
        include_bytes!(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../../resources/browser_sdk/",
            $name
        ))
    };
}

#[derive(Deserialize)]
struct Lock {
    sha256: String,
    files: Vec<String>,
}

#[derive(Deserialize)]
struct Node {
    sha256: String,
}

pub(super) fn install(base: &Path, mirror: &mut super::mount::Mirror) -> Result<Image> {
    let location = base.join("browser_sdk");
    let mut pins = Pins::default();
    let root = pins.directory(&location)?.path;
    let node: Node = serde_json::from_slice(sdk!("node-runtime.json")).map_err(io::Error::other)?;
    let (binary, sha256) = mirror.copy(base, &root.join("node.exe"))?;
    if hex::encode(sha256) != node.sha256 {
        return Err(Error::Unsupported);
    }
    let directory = binary.path.parent().ok_or(Error::FileScope)?.to_owned();
    let mut tools = Vec::new();
    let mut directories = BTreeSet::new();
    let mut add = |file: &str| -> Result<[u8; 32]> {
        let path = paths::inside(&root, Path::new(file))?;
        let relative = path.strip_prefix(&root).map_err(|_| Error::FileScope)?;
        let mut next = root.clone();
        for part in relative.parent().ok_or(Error::FileScope)?.components() {
            next.push(part);
            if directories.insert(next.clone()) {
                pins.pin_directory(&next)?;
            }
        }
        let (asset, digest) = mirror.copy(base, &path)?;
        tools.push(ScriptTool {
            directory: directory.clone(),
            readable: asset.path,
            digest,
        });
        Ok(digest)
    };
    macro_rules! scripts {
            ($($name:literal),+ $(,)?) => {
                $(if add($name)? != <[u8; 32]>::from(Sha256::digest(sdk!($name))) {
                    return Err(Error::Unsupported);
                })+
            };
        }
    scripts!(
        "package.json",
        "launch.cjs",
        "scenario-runner.cjs",
        "actions.cjs",
        "form-evidence.cjs",
        "stored-backup.cjs",
        "observations.cjs",
        "dialogs.cjs",
        "file-selection.cjs",
        "preview.cjs",
        "schemas.json",
    );
    let lock: Lock =
        serde_json::from_slice(sdk!("webkit-runtime.json")).map_err(io::Error::other)?;
    let mut aggregate = Sha256::new();
    for file in lock.files {
        let digest = add(&format!("node_modules/playwright-core/{file}"))?;
        aggregate.update(file.as_bytes());
        aggregate.update([0]);
        aggregate.update(digest);
    }
    if hex::encode(aggregate.finalize()) != lock.sha256 {
        return Err(Error::Unsupported);
    }
    Ok(Image {
        binary,
        sha256,
        installation: None,
        bundled_bootstrap: None,
        tools,
    })
}

impl FrozenInputs {
    pub fn browser_webkit(
        &self,
        sandbox: &Sandbox,
        parent: &ProposedAction,
        timeout: Duration,
    ) -> Result<BrowserService> {
        if parent.workspace_id != self.workspace_id()
            || parent.tool != "run_browser"
            || parent.high_risk
            || parent.targets != Targets::AllInside
            || !matches!(parent.effect, Effect::WorkspaceCommand { read_only: true })
        {
            return Err(Error::FileScope);
        }
        let workspace = self.browser_workspace(sandbox)?;
        let launcher = workspace
            .webkit_worker()?
            .binary
            .path
            .with_file_name("launch.cjs");
        let mut command = workspace.prepare_command(
            CommandRequest {
                program: "browser-webkit".into(),
                arguments: vec![
                    "--no-global-search-paths".into(),
                    launcher.to_str().ok_or(Error::FileScope)?.into(),
                ],
                cwd: ".".into(),
                access: Access::ReadOnly,
                timeout,
                output_limit: 2 * 1024 * 1024,
            },
            ImageSource::WebKit,
            false,
        )?;
        command.proposed.tool = parent.tool.clone();
        command.proposed.fingerprint = Sha256::digest(
            serde_json::to_vec(&(
                "browser-webkit/1",
                parent.fingerprint,
                command.proposed.fingerprint,
                self.digest(),
            ))
            .map_err(io::Error::other)?,
        )
        .into();
        command.snapshot = Some(self.clone());
        Ok(BrowserService(PreparedStdio(command)))
    }
}
