use std::sync::LazyLock;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::{Error, Result};

macro_rules! sdk {
    ($name:literal) => {
        include_bytes!(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../../resources/browser_sdk/",
            $name
        ))
    };
}

macro_rules! assets {
    ($($name:literal),+ $(,)?) => {{
        let mut hash = Sha256::new();
        $(
            hash.update(concat!($name, "\0"));
            hash.update(sdk!($name));
        )+
        hex::encode(hash.finalize())
    }};
}

pub fn sdk_version() -> &'static str {
    static VERSION: LazyLock<String> = LazyLock::new(|| {
        serde_json::from_slice::<Value>(sdk!("package.json")).expect("pinned SDK manifest")
            ["dependencies"]["playwright-core"].as_str().expect("pinned playwright version").to_owned()
    });
    &VERSION
}

/// Keep the exact byte order used by BrowserHost.attach. An update to the
/// browser SDK requires building the broker with those same packaged files.
pub fn asset_digest() -> &'static str {
    static DIGEST: LazyLock<String> = LazyLock::new(|| {
        assets!(
            "actions.cjs",
            "form-evidence.cjs",
            "stored-backup.cjs",
            "observations.cjs",
            "schemas.json",
            "preview.cjs",
            "scenario-runner.cjs",
            "electron.cjs",
            "electron-touch.cjs",
            "electron-dialogs.cjs",
            "dialogs.cjs",
            "file-selection.cjs",
        )
    });
    &DIGEST
}

pub(crate) fn webkit_version() -> &'static str {
    static VERSION: LazyLock<String> = LazyLock::new(|| {
        serde_json::from_slice::<Value>(sdk!("webkit-runtime.json"))
            .expect("pinned WebKit manifest")["browser"]
            .as_str()
            .expect("WebKit version")
            .to_owned()
    });
    &VERSION
}

pub fn webkit_digest() -> &'static str {
    static DIGEST: LazyLock<String> = LazyLock::new(|| {
        let mut hash = Sha256::new();
        hash.update(asset_digest());
        hash.update(assets!(
            "launch.cjs",
            "package.json",
            "node-runtime.json",
            "webkit-runtime.json"
        ));
        hex::encode(hash.finalize())
    });
    &DIGEST
}

pub(crate) fn is_hex(value: &str, required: usize) -> bool {
    value.len() == required
        && value
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
}

pub(crate) fn action(name: &str) -> Result<&'static jsonschema::Validator> {
    static SCHEMAS: LazyLock<std::collections::BTreeMap<String, jsonschema::Validator>> =
        LazyLock::new(|| {
            let source = serde_json::from_slice::<Value>(sdk!("schemas.json"))
                .expect("pinned browser action schemas");
            source
                .as_object()
                .expect("browser action map")
                .iter()
                .map(|(name, case)| {
                    (
                        name.clone(),
                        jsonschema::validator_for(case).expect("packaged action contract"),
                    )
                })
                .collect()
        });
    SCHEMAS.get(name).ok_or(Error::Invalid)
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Capability {
    pub protocol: u8,
    pub electron: String,
    pub chromium: String,
    pub sdk: String,
    pub assets: String,
    pub host: String,
}

impl Capability {
    pub(crate) fn parse(value: Value) -> Result<Self> {
        let capability: Self = serde_json::from_value(value).map_err(|_| Error::Capability)?;
        let version = |s: &str| {
            !s.is_empty()
                && s.len() <= 64
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b".-+".contains(&b))
        };
        if capability.protocol != 1
            || !version(&capability.electron)
            || !version(&capability.chromium)
            || capability.sdk != sdk_version()
            || capability.assets != asset_digest()
            || !is_hex(&capability.host, 64)
        {
            return Err(Error::Capability);
        }
        Ok(capability)
    }

    pub fn fingerprint(&self) -> String {
        // Keep the historical, key-sorted, space-separated JSON spelling.
        // Values have already passed the restricted ASCII version/hex checks.
        let canonical = format!(
            concat!(
                r#"{{"assets": "{}", "chromium": "{}", "electron": "{}", "#,
                r#""host": "{}", "protocol": 1, "sdk": "{}"}}"#,
            ),
            self.assets, self.chromium, self.electron, self.host, self.sdk,
        );
        format!("sha256:{}", hex::encode(Sha256::digest(canonical)))
    }
}
