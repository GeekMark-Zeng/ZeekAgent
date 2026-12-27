//! Typed package manifest. No package code is evaluated during discovery.
use super::*;
use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    #[serde(default = "revision")]
    schema_version: String,
    name: String,
    version: String,
    #[serde(default, rename = "description")]
    _description: String,
    components: Components,
    #[serde(default)]
    requirements: Requirements,
    #[serde(default)]
    permissions: Vec<String>,
}
fn revision() -> String {
    "1.0".into()
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Components {
    #[serde(default)]
    skills: Vec<String>,
    #[serde(default)]
    mcp: Vec<String>,
    #[serde(default)]
    workflows: Vec<String>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Requirements {
    #[serde(
        default,
        deserialize_with = "version",
        skip_serializing_if = "Option::is_none"
    )]
    python: Option<String>,
    #[serde(default)]
    pub packages: Vec<Requirement>,
    #[serde(default = "registry")]
    pub index_url: String,
}
// An absent minor is different from an explicitly supplied null or from a
// previously approved (and serialized) requirement for a particular minor.
fn version<'de, D: serde::Deserializer<'de>>(
    input: D,
) -> std::result::Result<Option<String>, D::Error> {
    String::deserialize(input).map(Some)
}
fn registry() -> String {
    "https://pypi.org/simple".into()
}
impl Default for Requirements {
    fn default() -> Self {
        Self {
            python: None,
            packages: vec![],
            index_url: registry(),
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Requirement {
    pub name: String,
    pub version: String,
    pub sha256: Vec<String>,
}

impl Requirement {
    pub fn line(&self) -> String {
        format!(
            "{}=={} {}",
            self.name,
            self.version,
            self.sha256
                .iter()
                .map(|v| format!("--hash=sha256:{v}"))
                .collect::<Vec<_>>()
                .join(" ")
        )
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Package {
    pub name: String,
    pub version: String,
    pub digest: String,
    pub components: Vec<Component>,
    pub requirements: Requirements,
    pub permissions: Vec<String>,
    pub executable_paths: BTreeSet<String>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Component {
    pub kind: String,
    pub name: String,
    pub path: String,
    pub definition: Value,
    pub assets: Vec<String>,
}

fn malformed() -> Error {
    invalid("Check the package manifest, declared components, permissions and dependency locks.")
}

fn package_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && !name.starts_with('-')
        && !name.ends_with('-')
        && !name.contains("--")
        && name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

fn package_version(version: &str) -> bool {
    let valid = |s: &str| {
        !s.is_empty()
            && s.bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".-".contains(&b))
    };
    let (part, build) = version
        .split_once('+')
        .map_or((version, None), |(v, k)| (v, Some(k)));
    let (part, prerelease) = part
        .split_once('-')
        .map_or((part, None), |(v, k)| (v, Some(k)));
    build.is_none_or(valid)
        && prerelease.is_none_or(valid)
        && part.split('.').count() == 3
        && part
            .split('.')
            .all(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()))
}

impl Requirements {
    pub fn unpinned_empty(&self) -> bool {
        self.python.is_none() && self.packages.is_empty()
    }

    fn validate(&self) -> Result<()> {
        let registry = url::Url::parse(&self.index_url).map_err(|_| malformed())?;
        if self
            .python
            .as_deref()
            .is_some_and(|version| version != "3.12")
            || registry.scheme() != "https"
            || registry.host().is_none()
            || !registry.username().is_empty()
            || registry.password().is_some()
            || registry.query().is_some()
            || registry.fragment().is_some()
            || self.index_url.contains(['\\', '\r', '\n', '\0', ' '])
        {
            return Err(malformed());
        }
        let token = |s: &str, allowed: &str| {
            s.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || allowed.as_bytes().contains(&b))
        };
        let mut names = BTreeSet::new();
        for item in &self.packages {
            let key = item
                .name
                .split(['.', '-', '_'])
                .filter(|v| !v.is_empty())
                .map(str::to_ascii_lowercase)
                .collect::<Vec<_>>()
                .join("-");
            if !token(&item.name, "_-.")
                || !token(&item.version, ".!+_-")
                || !names.insert(key)
                || item.sha256.is_empty()
                || item.sha256.iter().any(|s| {
                    s.len() != 64
                        || !s
                            .bytes()
                            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
                })
            {
                return Err(malformed());
            }
        }
        Ok(())
    }
}

impl Package {
    pub fn python(&self) -> bool {
        !self.requirements.packages.is_empty()
            || self.components.iter().any(|c| {
                c.kind == "mcp"
                    && matches!(
                        c.definition["connection"]["command"].as_str(),
                        Some("python" | "python3" | "${PLUGIN_PYTHON}")
                    )
            })
    }
    pub fn dependencies(&self) -> Vec<String> {
        let mut lines = vec![];
        if self.python() {
            lines.push(if self.requirements.unpinned_empty() {
                "Installed Python 3.11-3.14 in a dedicated environment without packages".into()
            } else {
                "Python 3.12 in a dedicated dependency environment".into()
            });
        }
        if !self.requirements.packages.is_empty() {
            lines.push(format!("Package index: {}", self.requirements.index_url));
            lines.extend(self.requirements.packages.iter().map(Requirement::line));
        }
        lines
    }
}

impl Archive {
    fn file(&self, path: &str) -> Result<&[u8]> {
        archive::normal(path)?;
        self.files
            .get(path)
            .map(Vec::as_slice)
            .ok_or_else(malformed)
    }
    fn skill(&self, directory: Option<&str>) -> Result<Component> {
        let prefix = directory.map_or_else(String::new, |s| format!("{s}/"));
        let path = format!("{prefix}SKILL.md");
        let data = self.file(&path)?;
        if data.len() > files::LIMIT {
            return Err(too_large());
        }
        let definition = if let Some(parent) = directory {
            skills::parse(data, parent.rsplit('/').next().ok_or_else(malformed)?)?
        } else {
            skills::package_definition(data)?
        };
        let name = field(&definition, "name")?.into();
        let assets = self
            .files
            .keys()
            .filter(|key| *key != &path)
            .filter_map(|key| key.strip_prefix(&prefix))
            .map(str::to_owned)
            .collect();
        Ok(Component {
            kind: "skill".into(),
            name,
            path,
            definition,
            assets,
        })
    }
    pub fn parse(&self, kind: &str) -> Result<Package> {
        let digest = self.digest()?;
        let executable_paths = self.executable.clone();
        if kind == "skill" {
            let skill = self.skill(None)?;
            return Ok(Package {
                name: skill.name.clone(),
                version: "0.0.0".into(),
                digest,
                components: vec![skill],
                requirements: Requirements::default(),
                permissions: vec![],
                executable_paths,
            });
        }
        let bytes = match (self.files.get("plugin.json"), self.files.get("plugin.yaml")) {
            (Some(blob), None) | (None, Some(blob)) => blob,
            _ => return Err(malformed()),
        };
        let raw = yaml::parse(bytes)?;
        let manifest: Manifest = serde_json::from_value(raw).map_err(|_| malformed())?;
        manifest.requirements.validate()?;
        if manifest.schema_version != "1.0"
            || !package_name(&manifest.name)
            || !package_version(&manifest.version)
            || manifest
                .permissions
                .iter()
                .any(|v| v.trim().is_empty() || v.chars().any(char::is_control))
        {
            return Err(malformed());
        }
        let mut seen = BTreeSet::new();
        let mut components = vec![];
        for dir in manifest.components.skills {
            if !seen.insert(dir.clone()) {
                return Err(malformed());
            }
            components.push(self.skill(Some(&dir))?);
        }
        for path in manifest.components.mcp {
            if !seen.insert(path.clone()) {
                return Err(malformed());
            }
            let bytes = self.file(&path)?;
            let raw = zeekagent_domain::strict_json(
                std::str::from_utf8(bytes)
                    .map_err(|_| malformed())?
                    .trim_start_matches('\u{feff}'),
            )
            .map_err(|_| malformed())?;
            for (name, definition) in zeekagent_mcp::parse(Some(bytes)).map_err(mcp::failure)? {
                let entry = &raw["mcpServers"][&name];
                let connection = entry.get("connection").unwrap_or(entry);
                if definition.id.is_some()
                    || !connection["transport"].is_string()
                    || connection["transport"] == "stdio"
                        && !connection["execution_mode"].is_string()
                    || name.contains(['/', '\\', ':'])
                {
                    return Err(malformed());
                }
                components.push(Component {
                    kind: "mcp".into(),
                    name,
                    path: path.clone(),
                    definition: json!(definition),
                    assets: vec![],
                });
            }
        }
        for path in manifest.components.workflows {
            if !seen.insert(path.clone()) {
                return Err(malformed());
            }
            let raw = yaml::parse(self.file(&path)?)?;
            let definition = crate::workflows::validate_plugin_template(&raw)?;
            components.push(Component {
                kind: "workflow".into(),
                name: field(&definition, "name")?.into(),
                path,
                definition,
                assets: vec![],
            });
        }
        let mut names = BTreeSet::new();
        if components.is_empty() || components.iter().any(|v| !names.insert((&v.kind, &v.name))) {
            return Err(malformed());
        }
        Ok(Package {
            name: manifest.name,
            version: manifest.version,
            digest,
            components,
            requirements: manifest.requirements,
            permissions: manifest.permissions,
            executable_paths,
        })
    }
}
