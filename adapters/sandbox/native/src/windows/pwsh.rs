//! PowerShell 7 is optional and only available to explicit, contained scripts.
//! Never resolve a shell, profile, dependency or extension from PATH.
use super::{Error, Pins, Result, host::ScriptTool, paths};
use serde_json::Value;
use std::{collections::BTreeSet, path::Path, sync::OnceLock};

const HOME: &str = r"C:\Program Files\PowerShell\7";
const REQUIRED: &[&str] = &[
    "pwsh.deps.json",
    "pwsh.runtimeconfig.json",
    "pwsh.dll",
    "hostfxr.dll",
    "hostpolicy.dll",
    "System.Management.Automation.dll",
];

#[derive(Default)]
pub(super) struct Registry {
    installed: OnceLock<bool>,
    pinned: OnceLock<Option<Engine>>,
}

pub(super) struct Engine {
    pub binary: paths::Target,
    pub digest: [u8; 32],
    pub dependencies: Vec<ScriptTool>,
    _pins: Pins,
}

impl Registry {
    pub fn resolve(&self) -> Result<&Engine> {
        self.pinned
            .get_or_init(|| Engine::open().ok())
            .as_ref()
            .ok_or(Error::Unsupported)
    }
}

impl super::Sandbox {
    /// Availability is a hint only. Admission seals the exact installation
    /// on first use and includes its dependencies in the action fingerprint.
    pub fn has_pwsh(&self) -> bool {
        if let Some(engine) = self.0.pwsh.pinned.get() {
            return engine.is_some();
        }
        *self.0.pwsh.installed.get_or_init(|| {
            let mut pins = Pins::default();
            let Ok(root) = pins.directory(Path::new(HOME)) else {
                return false;
            };
            paths::private_asset(&root.path.join("pwsh.exe")).is_ok()
                && REQUIRED
                    .iter()
                    .all(|name| paths::private_asset(&root.path.join(name)).is_ok())
        })
    }
}

impl Engine {
    fn open() -> Result<Self> {
        let mut pins = Pins::default();
        let root = pins.directory(Path::new(HOME))?.path;
        let (binary, digest) = pins.pin_file(&root.join("pwsh.exe"), true)?;
        let mut files = BTreeSet::from_iter(REQUIRED.iter().map(|name| name.to_string()));
        let protected = paths::private_asset(&root.join("pwsh.deps.json"))?;
        if protected.metadata()?.len() > 4 * 1024 * 1024 {
            return Err(Error::FileLimit);
        }
        let document: Value =
            serde_json::from_reader(&protected).map_err(|_| Error::Unsupported)?;
        let name = document["runtimeTarget"]["name"]
            .as_str()
            .ok_or(Error::Unsupported)?;
        let sections = document["targets"][name]
            .as_object()
            .ok_or(Error::Unsupported)?;
        if !sections.keys().any(|key| key.starts_with("pwsh/7.")) {
            return Err(Error::Unsupported);
        }
        // The standalone distribution flattens library paths to file names.
        // Runtime helpers and package installers are not command dependencies.
        for section in sections.values() {
            for kind in ["runtime", "native"] {
                if let Some(parts) = section[kind].as_object() {
                    for part in parts.keys() {
                        let name = Path::new(part)
                            .file_name()
                            .and_then(|v| v.to_str())
                            .ok_or(Error::Unsupported)?;
                        if name.ends_with(".dll") {
                            files.insert(name.to_owned());
                        }
                    }
                }
            }
        }
        for kind in ["Management", "Utility", "Security", "Host"] {
            let module = format!("Microsoft.PowerShell.{kind}");
            pins.directory(&root.join("Modules").join(&module))?;
            files.insert(format!("Modules/{module}/{module}.psd1"));
        }
        files.insert("Modules/Microsoft.PowerShell.Security/Security.types.ps1xml".into());
        if files.len() > 512 {
            return Err(Error::FileLimit);
        }
        let mut dependencies = Vec::with_capacity(files.len());
        for name in files {
            let path = paths::inside(&root, Path::new(&name))?;
            let (asset, digest) = pins.pin_file(&path, true)?;
            dependencies.push(ScriptTool {
                directory: root.clone(),
                readable: asset.path,
                digest,
            });
        }
        Ok(Self {
            binary,
            digest,
            dependencies,
            _pins: pins,
        })
    }
}
