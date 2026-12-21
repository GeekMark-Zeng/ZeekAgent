//! Only identity modes that explicitly select a host profile can enter this module.
//! The model never supplies a path, profile override, executable, URL or environment name.

use std::{
    collections::BTreeMap,
    env,
    fs::File,
    io::Read,
    path::{Component, Path, PathBuf},
};

use serde_json::Value;
use zeekagent_models::{Binding, client::Material};
use zeroize::Zeroizing;

use super::secrets::unavailable;
use crate::Result;

fn absolute(value: &str) -> Result<PathBuf> {
    let path = if let Some(relative) = value
        .strip_prefix("~/")
        .or_else(|| value.strip_prefix("~\\"))
    {
        let relative = Path::new(relative);
        if !relative
            .components()
            .all(|v| matches!(v, Component::Normal(_)))
        {
            return Err(unavailable());
        }
        env::home_dir().ok_or_else(unavailable)?.join(relative)
    } else {
        PathBuf::from(value)
    };
    if !path.is_absolute()
        || path.file_name().is_none()
        || path.components().any(|v| matches!(v, Component::ParentDir))
    {
        return Err(unavailable());
    }
    Ok(path)
}

#[cfg(windows)]
fn open(path: &Path) -> Result<(File, Vec<File>)> {
    use std::{
        fs::OpenOptions,
        os::windows::fs::{MetadataExt, OpenOptionsExt},
        path::Prefix,
    };

    const OPEN_REPARSE_POINT: u32 = 0x00200000;
    const BACKUP_SEMANTICS: u32 = 0x02000000;
    const TRAVERSE_AND_ATTRIBUTES: u32 = 0x20 | 0x80;
    const SHARE_READ: u32 = 1;
    const REPARSE_POINT: u32 = 0x400;

    let Some(Component::Prefix(prefix)) = path.components().next() else {
        return Err(unavailable());
    };
    if !matches!(prefix.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_)) {
        return Err(unavailable());
    }
    for part in path.components() {
        if let Component::Normal(name) = part {
            let text = name.to_str().ok_or_else(unavailable)?;
            let stem = text.split('.').next().unwrap_or("").to_ascii_uppercase();
            if text.is_empty()
                || text.ends_with(['.', ' '])
                || text.contains([':', '*', '?', '"', '<', '>', '|'])
                || text.chars().any(char::is_control)
                || matches!(
                    stem.as_str(),
                    "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
                )
                || ((stem.starts_with("LPT") || stem.starts_with("COM")) && stem.len() == 4)
            {
                return Err(unavailable());
            }
        }
    }
    let mut parents = path
        .ancestors()
        .skip(1)
        .filter(|v| v.parent().is_some())
        .collect::<Vec<_>>();
    let mut pins = Vec::with_capacity(parents.len());
    while let Some(parent) = parents.pop() {
        let file = OpenOptions::new()
            .access_mode(TRAVERSE_AND_ATTRIBUTES)
            .share_mode(SHARE_READ)
            .custom_flags(OPEN_REPARSE_POINT | BACKUP_SEMANTICS)
            .open(parent)
            .map_err(|_| unavailable())?;
        let attrs = file.metadata().map_err(|_| unavailable())?;
        if !attrs.is_dir() || attrs.file_attributes() & REPARSE_POINT != 0 {
            return Err(unavailable());
        }
        pins.push(file);
    }
    let file = OpenOptions::new()
        .read(true)
        .share_mode(SHARE_READ)
        .custom_flags(OPEN_REPARSE_POINT)
        .open(path)
        .map_err(|_| unavailable())?;
    let metadata = file.metadata().map_err(|_| unavailable())?;
    if metadata.file_attributes() & REPARSE_POINT != 0
        || !metadata.is_file()
        || winapi_util::file::information(&file)
            .map_err(|_| unavailable())?
            .number_of_links()
            != 1
    {
        return Err(unavailable());
    }
    Ok((file, pins))
}

#[cfg(unix)]
fn open(path: &Path) -> Result<(File, Vec<File>)> {
    use std::{fs, os::unix::fs::MetadataExt};
    let before = fs::symlink_metadata(path).map_err(|_| unavailable())?;
    if !before.is_file()
        || before.nlink() != 1
        || fs::canonicalize(path).map_err(|_| unavailable())? != path
    {
        return Err(unavailable());
    }
    let file = File::open(path).map_err(|_| unavailable())?;
    let after = file.metadata().map_err(|_| unavailable())?;
    if before.ino() != after.ino()
        || before.dev() != after.dev()
        || after.nlink() != 1
        || !after.is_file()
        || fs::canonicalize(path).map_err(|_| unavailable())? != path
    {
        return Err(unavailable());
    }
    Ok((file, vec![]))
}

#[cfg(not(any(windows, unix)))]
fn open(_: &Path) -> Result<(File, Vec<File>)> {
    Err(unavailable())
}

fn read(raw: &str) -> Result<Zeroizing<String>> {
    let (file, _pins) = open(&absolute(raw)?)?;
    const MAX: u64 = 1_048_576;
    let size = file.metadata().map_err(|_| unavailable())?.len();
    if size == 0 || size > MAX {
        return Err(unavailable());
    }
    let mut data = Zeroizing::new(String::with_capacity(size as usize));
    file.take(MAX + 1)
        .read_to_string(&mut data)
        .map_err(|_| unavailable())?;
    if data.len() as u64 != size || data.contains('\0') {
        return Err(unavailable());
    }
    Ok(data)
}

fn location(options: &Value, key: &str, variable: &str, default: &str) -> String {
    options[key]
        .as_str()
        .map(String::from)
        .or_else(|| env::var(variable).ok())
        .unwrap_or_else(|| default.to_owned())
}

type Fields<'a> = BTreeMap<&'a str, &'a str>;

fn section<'a>(content: &'a str, profile: &str) -> Result<Fields<'a>> {
    let mut active = false;
    let mut found = false;
    let mut fields = BTreeMap::new();
    for line in content.lines().map(str::trim) {
        if line.is_empty() || line.starts_with(['#', ';']) {
            continue;
        }
        if let Some(name) = line.strip_prefix('[').and_then(|v| v.strip_suffix(']')) {
            active = name.trim() == profile;
            if active && found {
                return Err(unavailable());
            }
            found |= active;
        } else if active {
            let (key, value) = line.split_once('=').ok_or_else(unavailable)?;
            let key = key.trim();
            if key.is_empty() || fields.insert(key, value.trim()).is_some() {
                return Err(unavailable());
            }
        }
    }
    if !found || fields.is_empty() {
        return Err(unavailable());
    }
    Ok(fields)
}

fn required<'a>(values: &Fields<'a>, name: &str) -> Result<&'a str> {
    values
        .get(name)
        .copied()
        .filter(|v| !v.is_empty())
        .ok_or_else(unavailable)
}

fn material(fields: Fields<'_>) -> Result<Material> {
    Ok(Material::profile(serde_json::to_string(&fields)?))
}

fn aws(options: &Value) -> Result<Material> {
    let profile = options["profile"].as_str().unwrap_or("default");
    let config = options["credentials_path"].is_null() && options["config_path"].is_string();
    let path = if config {
        options["config_path"]
            .as_str()
            .ok_or_else(unavailable)?
            .to_string()
    } else {
        location(
            options,
            "credentials_path",
            "AWS_SHARED_CREDENTIALS_FILE",
            "~/.aws/credentials",
        )
    };
    let raw = read(&path)?;
    let name = if config && profile != "default" {
        format!("profile {profile}")
    } else {
        profile.to_owned()
    };
    let values = section(&raw, &name)?;
    if values.keys().any(|key| {
        matches!(
            *key,
            "credential_process"
                | "role_arn"
                | "source_profile"
                | "sso_session"
                | "web_identity_token_file"
                | "credential_source"
        )
    }) {
        return Err(unavailable());
    }
    let mut result = Fields::from([
        ("access_key_id", required(&values, "aws_access_key_id")?),
        (
            "secret_access_key",
            required(&values, "aws_secret_access_key")?,
        ),
    ]);
    if let Some(token) = values.get("aws_session_token") {
        result.insert("session_token", token);
    }
    material(result)
}

fn databricks(options: &Value) -> Result<Material> {
    let path = location(
        options,
        "config_path",
        "DATABRICKS_CONFIG_FILE",
        "~/.databrickscfg",
    );
    let raw = read(&path)?;
    let values = section(&raw, options["profile"].as_str().unwrap_or("DEFAULT"))?;
    let mut output = Fields::from([("host", required(&values, "host")?)]);
    if let Some(token) = values.get("token") {
        if values.contains_key("client_secret") {
            return Err(unavailable());
        }
        output.insert("token", token);
    } else {
        output.insert("client_id", required(&values, "client_id")?);
        output.insert("client_secret", required(&values, "client_secret")?);
    }
    material(output)
}

fn oci(options: &Value) -> Result<Material> {
    let raw = read(options["config_file"].as_str().ok_or_else(unavailable)?)?;
    let values = section(&raw, options["profile"].as_str().unwrap_or("DEFAULT"))?;
    let key = read(required(&values, "key_file")?)?;
    let mut output = Fields::from([("private_key", key.as_str())]);
    if let Some(password) = values.get("pass_phrase") {
        output.insert("pass_phrase", password);
    }
    let token;
    if let Some(path) = values.get("security_token_file") {
        token = read(path)?;
        output.insert("token", token.trim());
    } else {
        for key in ["tenancy", "user", "fingerprint"] {
            output.insert(key, required(&values, key)?);
        }
    }
    material(output)
}

fn google(options: &Value) -> Result<Material> {
    let path = if let Some(path) = options["config_path"]
        .as_str()
        .map(String::from)
        .or_else(|| env::var("GOOGLE_APPLICATION_CREDENTIALS").ok())
    {
        path
    } else {
        let base = if let Some(root) = env::var_os("CLOUDSDK_CONFIG") {
            PathBuf::from(root)
        } else if cfg!(windows) {
            PathBuf::from(env::var_os("APPDATA").ok_or_else(unavailable)?).join("gcloud")
        } else {
            env::home_dir()
                .ok_or_else(unavailable)?
                .join(".config/gcloud")
        };
        base.join("application_default_credentials.json")
            .into_os_string()
            .into_string()
            .map_err(|_| unavailable())?
    };
    let mut document = read(&path)?;
    Ok(Material::profile(std::mem::take(&mut *document)))
}

fn azure(options: &Value) -> Result<Material> {
    if let Ok(path) = env::var("AZURE_FEDERATED_TOKEN_FILE") {
        let token = read(&path)?;
        let tenant = env::var("AZURE_TENANT_ID").map_err(|_| unavailable())?;
        let client = options["client_id"]
            .as_str()
            .map(String::from)
            .or_else(|| env::var("AZURE_CLIENT_ID").ok())
            .ok_or_else(unavailable)?;
        return material(Fields::from([
            ("mode", "workload"),
            ("tenant_id", &tenant),
            ("client_id", &client),
            ("assertion", token.trim()),
        ]));
    }
    if let Ok(url) = env::var("IDENTITY_ENDPOINT") {
        let key = Zeroizing::new(env::var("IDENTITY_HEADER").map_err(|_| unavailable())?);
        return material(Fields::from([
            ("mode", "app_service"),
            ("endpoint", &url),
            ("key", &key),
        ]));
    }
    Ok(Material::anonymous())
}

pub(super) async fn resolve(binding: &Binding) -> Result<Material> {
    let raw = binding.definition().as_json();
    let mode = raw["cloud_identity"]["mode"].as_str();
    if !matches!(
        mode,
        Some("google_adc" | "aws_profile" | "databricks_profile" | "azure_managed_identity")
    ) && raw["oci"]["auth_mode"] != "profile"
    {
        return Ok(Material::anonymous());
    }
    let target = binding.clone();
    tokio::task::spawn_blocking(move || {
        let raw = target.definition().as_json();
        let selected = &raw["cloud_identity"];
        match selected["mode"].as_str() {
            Some("aws_profile") => aws(selected),
            Some("databricks_profile") => databricks(selected),
            Some("google_adc") => google(selected),
            Some("azure_managed_identity") => azure(selected),
            _ if raw["oci"]["auth_mode"] == "profile" => oci(&raw["oci"]),
            _ => Err(unavailable()),
        }
    })
    .await
    .map_err(|_| unavailable())?
}
