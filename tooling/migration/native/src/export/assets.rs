//! Validate references before copying their bytes into the private staging
//! area. A configuration reference must stay a reference after transfer.
use super::{Error, MAX, Result, field, input, parse, sha};
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};

fn env(value: &str) -> bool {
    let Some(body) = value.strip_prefix('$') else {
        return false;
    };
    let name = body
        .strip_prefix('{')
        .and_then(|s| s.strip_suffix('}'))
        .unwrap_or(body);
    name.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

fn reference(v: &str) -> bool {
    if env(v) {
        return true;
    }
    v.split_once([' ', '\t']).is_some_and(|(head, tail)| {
        matches!(
            head.to_ascii_lowercase().as_str(),
            "bearer" | "basic" | "token"
        ) && env(tail.trim_start_matches([' ', '\t']))
    })
}

pub fn safe(value: &Value, depth: u8) -> Result<()> {
    if depth > 64 {
        return Err(Error::Configuration);
    }
    match value {
        Value::Object(map) => {
            for (name, item) in map {
                let key = name.to_ascii_lowercase().replace('-', "_");
                if key == "env"
                    && item
                        .as_object()
                        .is_some_and(|pairs| pairs.values().any(|v| !v.as_str().is_some_and(env)))
                {
                    return Err(Error::Configuration);
                }
                if matches!(
                    key.as_str(),
                    "api_key"
                        | "apikey"
                        | "access_token"
                        | "refresh_token"
                        | "client_secret"
                        | "authorization"
                        | "proxy_authorization"
                        | "password"
                        | "private_key"
                        | "x_api_key"
                        | "cookie"
                        | "x_auth_token"
                        | "x_access_token"
                        | "secret_access_key"
                ) && !item.is_null()
                    && item != ""
                    && !item.as_str().is_some_and(reference)
                {
                    return Err(Error::Configuration);
                }
                safe(item, depth + 1)?;
            }
        }
        Value::Array(values) => {
            for item in values {
                safe(item, depth + 1)?
            }
        }
        _ => (),
    }
    Ok(())
}

fn object(item: &Value) -> Result<(&str, u64)> {
    let name = field(item, "digest")?
        .strip_prefix("sha256:")
        .ok_or(Error::Assets)?;
    let size = item["byte_length"].as_u64().ok_or(Error::Assets)?;
    if name.len() != 64
        || !name
            .bytes()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
    {
        return Err(Error::Assets);
    }
    Ok((name, size))
}

fn path(value: &str) -> Result<()> {
    if value.contains(['\\', ':', '\0']) || value.split('/').any(|p| matches!(p, "" | "." | "..")) {
        return Err(Error::Assets);
    }
    Ok(())
}

struct Assets<'a> {
    source: &'a Path,
    objects: PathBuf,
    seen: BTreeMap<String, u64>,
    files: BTreeMap<String, Value>,
    names: BTreeSet<String>,
}

impl Assets<'_> {
    fn publish(&mut self, name: &str, hash: &str, size: u64, mut src: impl Read) -> Result<()> {
        if !self.names.insert(name.to_lowercase()) {
            return Err(Error::Assets);
        }
        if let Some(prior) = self.seen.get(hash) {
            if *prior != size {
                return Err(Error::Assets);
            }
        } else {
            input::capacity(&self.objects, size)?;
            let mut out = File::create_new(self.objects.join(hash))?;
            let mut hasher = Sha256::new();
            let mut count = 0;
            let mut buf = vec![0; 64 * 1024];
            loop {
                let n = src.read(&mut buf)?;
                if n == 0 {
                    break;
                }
                count += n as u64;
                if count > size {
                    return Err(Error::Assets);
                }
                hasher.update(&buf[..n]);
                out.write_all(&buf[..n])?;
            }
            out.sync_all()?;
            if count != size || hex::encode(hasher.finalize()) != hash {
                return Err(Error::Assets);
            }
            self.seen.insert(hash.into(), size);
        }
        self.files
            .insert(name.to_owned(), json!({"size":size,"sha256":hash}));
        Ok(())
    }

    fn blob(&mut self, item: &Value) -> Result<()> {
        let (hash, size) = object(item)?;
        let name = format!("blobs/{hash}");
        if let Some(entry) = self.files.get(&name) {
            if entry["size"] != size {
                return Err(Error::Assets);
            }
            return Ok(());
        }
        let src = input::file(&self.source.join(&name))?;
        if src.metadata()?.len() != size {
            return Err(Error::Assets);
        }
        self.publish(&name, hash, size, src)
    }

    fn snapshots(&mut self, db: &Connection) -> Result<()> {
        let mut query = db.prepare("SELECT snapshot_json FROM zeek_artifacts")?;
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            let artifact = parse(&row.get::<_, String>(0)?)?;
            match field(&artifact, "status")? {
                "ready" => self.blob(&artifact)?,
                "unavailable" => (),
                _ => return Err(Error::Assets),
            }
        }
        let mut manifests = BTreeSet::new();
        let mut query = db.prepare("SELECT snapshot_json FROM zeek_snapshots")?;
        let mut rows = query.query([])?;
        while let Some(row) = rows.next()? {
            let snapshot = parse(&row.get::<_, String>(0)?)?;
            let manifest = &snapshot["manifest"];
            let (hash, size) = object(manifest)?;
            if size > MAX as u64 {
                return Err(Error::Assets);
            }
            self.blob(manifest)?;
            if !manifests.insert(hash.to_owned()) {
                continue;
            }
            let mut data = String::new();
            input::file(&self.objects.join(hash))?
                .take(size + 1)
                .read_to_string(&mut data)?;
            let mut tree = parse(&data)?;
            tree.sort_all_objects();
            if tree["schema_version"] != 1
                || serde_json::to_string(&tree)? != data
                || sha(&data) != hash
            {
                return Err(Error::Assets);
            }
            let mut names = BTreeSet::new();
            for folder in tree["directories"].as_array().ok_or(Error::Assets)? {
                let key = folder.as_str().ok_or(Error::Assets)?;
                path(key)?;
                if !names.insert(key) {
                    return Err(Error::Assets);
                }
            }
            for file in tree["files"].as_array().ok_or(Error::Assets)? {
                let key = field(file, "path")?;
                path(key)?;
                if !names.insert(key) || !file["executable"].is_boolean() {
                    return Err(Error::Assets);
                }
                self.blob(file)?;
            }
        }
        Ok(())
    }

    fn config(&mut self, name: &str, folder: bool, level: u8) -> Result<()> {
        if level > 64 {
            return Err(Error::Assets);
        }
        let file = self.source.join(name);
        if folder {
            let _pins = input::pin(&file)?;
            for item in fs::read_dir(file)? {
                let item = item?;
                let leaf = item.file_name();
                let next = format!("{name}/{}", leaf.to_str().ok_or(Error::Assets)?);
                self.config(&next, item.file_type()?.is_dir(), level + 1)?;
            }
            return Ok(());
        }
        let source = input::file(&file)?;
        let suffix = file
            .extension()
            .and_then(|s| s.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        let structured = matches!(suffix.as_str(), "json" | "yaml" | "yml");
        let limit = if structured { 4 * 1024 * 1024 } else { MAX };
        if source.metadata()?.len() > limit as u64 {
            return Err(Error::Assets);
        }
        let mut raw = Vec::new();
        source.take(limit as u64 + 1).read_to_end(&mut raw)?;
        if raw.len() > limit {
            return Err(Error::Assets);
        }
        if structured {
            let bytes = raw.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&raw);
            let item = if suffix == "json" {
                parse(std::str::from_utf8(bytes).map_err(|_| Error::Configuration)?)?
            } else {
                zeekagent_storage::configuration::parse_document(bytes)
                    .map_err(|_| Error::Configuration)?
            };
            safe(&item, 0)?;
        }
        self.publish(name, &sha(&raw), raw.len() as u64, raw.as_slice())
    }
}

pub fn transfer(db: &Connection, source: &Path, package: &Path) -> Result<BTreeMap<String, Value>> {
    let objects = package.join("objects");
    fs::create_dir(&objects)?;
    let mut assets = Assets {
        source,
        objects,
        seen: BTreeMap::new(),
        files: BTreeMap::new(),
        names: BTreeSet::new(),
    };
    assets.snapshots(db)?;
    for name in [
        "config.yaml",
        "mcp.json",
        "AGENTS.md",
        "home/.agents/AGENTS.md",
        "agents",
        "skills",
        "mcp",
        "commands",
        "home/.agents/skills",
        "workflows",
        "plugins",
    ] {
        // Check each prefix before probing a nested source, including an
        // apparently missing leaf under an untrusted directory junction.
        let mut entry = source.to_owned();
        let mut missing = false;
        let mut parts = name.split('/').peekable();
        while let Some(part) = parts.next() {
            entry.push(part);
            match entry.symlink_metadata() {
                Ok(_) if parts.peek().is_some() => input::directory(&entry)?,
                Ok(_) => (),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                    missing = true;
                    break;
                }
                Err(_) => return Err(Error::Path),
            }
        }
        if !missing {
            assets.config(
                name,
                !matches!(
                    name,
                    "config.yaml" | "mcp.json" | "AGENTS.md" | "home/.agents/AGENTS.md"
                ),
                0,
            )?;
        }
    }
    Ok(assets.files)
}
