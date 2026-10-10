use serde_json::{Value, json};
use std::{
    backtrace::Backtrace,
    fs::OpenOptions,
    io::{self, Write},
    path::{Path, PathBuf},
    sync::{Mutex, Once, OnceLock},
    time::{SystemTime, UNIX_EPOCH},
};

static LOG: OnceLock<Mutex<DiagnosticLog>> = OnceLock::new();
static PANIC_PATH: OnceLock<PathBuf> = OnceLock::new();
static PANIC_HOOK: Once = Once::new();
const MAX_RECORD: usize = 64 * 1024;

pub struct DiagnosticLog {
    path: PathBuf,
    max_bytes: u64,
}

impl DiagnosticLog {
    pub fn new(path: PathBuf, max_bytes: u64) -> io::Result<Self> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        OpenOptions::new().create(true).append(true).open(&path)?;
        Ok(Self { path, max_bytes })
    }

    pub fn write(&mut self, event: &str, fields: Value, durable: bool) -> io::Result<()> {
        let entry = json!({
            "timestamp_ms": SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis(),
            "pid": std::process::id(),
            "thread": std::thread::current().name().unwrap_or("unnamed"),
            "event": event,
            "fields": sanitize_value(fields),
        });
        let mut encoded = serde_json::to_vec(&entry)?;
        encoded.push(b'\n');
        if self
            .path
            .metadata()
            .is_ok_and(|meta| meta.len() + encoded.len() as u64 > self.max_bytes)
        {
            let oldest = self.path.with_extension("2.log");
            if oldest.exists() {
                std::fs::remove_file(&oldest)?;
            }
            let previous = self.path.with_extension("1.log");
            if previous.exists() {
                std::fs::rename(&previous, &oldest)?;
            }
            std::fs::rename(&self.path, &previous)?;
        }
        let mut file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.path)?;
        file.write_all(&encoded)?;
        file.flush()?;
        if durable {
            file.sync_all()?;
        }
        Ok(())
    }
}

fn sanitize_text(value: &str) -> String {
    static PATTERNS: OnceLock<Vec<regex::Regex>> = OnceLock::new();
    let patterns = PATTERNS.get_or_init(|| [
        r#"(?i)(bearer\s+)[^\s\"']+"#,
        r#"(?i)((?:api[_-]?key|access[_-]?token|authorization|password|secret)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;&}]+"#,
        r"(https?://)[^\s/@:]+:[^\s/@]+@",
    ].into_iter().map(|pattern| regex::Regex::new(pattern).expect("Static diagnostic redaction pattern")).collect());
    let mut result = value.chars().take(MAX_RECORD).collect::<String>();
    for pattern in patterns {
        result = pattern.replace_all(&result, "${1}[redacted]").into_owned();
    }
    result
}

fn sanitize_value(value: Value) -> Value {
    match value {
        Value::String(value) => Value::String(sanitize_text(&value)),
        Value::Array(items) => Value::Array(items.into_iter().map(sanitize_value).collect()),
        Value::Object(items) => Value::Object(
            items
                .into_iter()
                .map(|(key, value)| {
                    let sensitive = [
                        "authorization",
                        "password",
                        "secret",
                        "api_key",
                        "access_token",
                    ]
                    .contains(&key.to_lowercase().as_str());
                    (
                        key,
                        if sensitive {
                            Value::String("[redacted]".into())
                        } else {
                            sanitize_value(value)
                        },
                    )
                })
                .collect(),
        ),
        other => other,
    }
}

pub fn initialize(path: &Path) -> io::Result<()> {
    let log = DiagnosticLog::new(path.to_owned(), 4 * 1024 * 1024)?;
    let _ = PANIC_PATH.set(path.with_extension("panic.log"));
    let _ = LOG.set(Mutex::new(log));
    record(
        "desktop_start",
        json!({"version": env!("CARGO_PKG_VERSION"), "debug": cfg!(debug_assertions), "os": std::env::consts::OS, "arch": std::env::consts::ARCH}),
    );
    Ok(())
}

pub fn path() -> Option<String> {
    LOG.get()?
        .lock()
        .ok()
        .map(|log| log.path.display().to_string())
}

pub fn record(event: &str, fields: Value) {
    write(event, fields, false);
}

fn write(event: &str, fields: Value, durable: bool) {
    if let Some(log) = LOG.get() {
        // A panic may interrupt a diagnostic write. Never deadlock its panic hook.
        match log.try_lock() {
            Ok(mut log) => {
                let _ = log.write(event, fields, durable);
            }
            Err(std::sync::TryLockError::Poisoned(error)) => {
                let _ = error.into_inner().write(event, fields, durable);
            }
            Err(std::sync::TryLockError::WouldBlock) => {
                if durable {
                    if let Some(path) = PANIC_PATH.get() {
                        if let Ok(mut fallback) = DiagnosticLog::new(path.clone(), 4 * 1024 * 1024)
                        {
                            let _ = fallback.write(event, fields, true);
                        }
                    }
                }
            }
        }
    }
}

pub fn install_panic_hook() {
    PANIC_HOOK.call_once(|| {
        let previous = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            let backtrace = Backtrace::force_capture().to_string();
            write(
                "rust_panic",
                json!({"panic": info.to_string(), "backtrace": backtrace}),
                true,
            );
            eprintln!("ZeekAgent native backtrace:\n{}", sanitize_text(&backtrace));
            previous(info);
        }));
    });
}
