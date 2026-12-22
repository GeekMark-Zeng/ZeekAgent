//! Compare a rendered assertion to the value the user action sent and
//! the *same* resource reopened after a subsequent navigation. Reports contain
//! digests, status and provenance, never HTTP bodies or arbitrary headers.
use super::protocol::{Reply, Request};
use super::{Scenario, Service, Value, json};
use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};
use sha2::{Digest, Sha256};
use std::collections::BTreeSet;

type Values = BTreeSet<String>;
const QUOTE: &AsciiSet = &NON_ALPHANUMERIC
    .remove(b'-')
    .remove(b'.')
    .remove(b'_')
    .remove(b'~');

fn hash(bytes: impl AsRef<[u8]>) -> String {
    format!("sha256:{}", hex::encode(Sha256::digest(bytes)))
}

fn atom(value: &Value) -> Option<String> {
    match value {
        Value::String(s) if !s.is_empty() => Some(s.to_owned()),
        Value::Number(_) | Value::Bool(_) => Some(value.to_string()),
        _ => None,
    }
}

fn expected(tool: &str, args: &Value) -> Values {
    match tool {
        "browser_verify_form_values" => args["fields"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|f| atom(&f["value"]))
            .collect(),
        "browser_verify_text_visible" => atom(&args["text"]).into_iter().collect(),
        "browser_verify_value" => atom(&args["value"]).into_iter().collect(),
        _ => Values::new(),
    }
}

fn data(bytes: &[u8], content: &str, wanted: &Values) -> (Values, Option<String>) {
    let mut values = Values::new();
    let mut id = None;
    if bytes.is_empty() || wanted.is_empty() {
        return (values, id);
    }
    let mime = content
        .split(';')
        .next()
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    if mime == "application/json" || mime.ends_with("+json") {
        let Ok(v) = serde_json::from_slice::<Value>(bytes) else {
            return (values, id);
        };
        id = v
            .get("record_id")
            .or_else(|| v.get("id"))
            .filter(|v| v.is_string() || v.is_i64() || v.is_u64())
            .and_then(atom)
            .filter(|s| s.chars().count() <= 512);
        let mut nodes = vec![&v];
        while values.len() < wanted.len()
            && let Some(f) = nodes.pop()
        {
            match f {
                Value::Array(items) => nodes.extend(items),
                Value::Object(map) => nodes.extend(map.values()),
                _ => {
                    if let Some(s) = atom(f)
                        && wanted.contains(&s)
                    {
                        values.insert(s);
                    }
                }
            }
        }
    } else if mime == "text/plain" {
        if let Ok(s) = std::str::from_utf8(bytes)
            && wanted.contains(s)
        {
            values.insert(s.to_owned());
        }
    } else if mime == "application/x-www-form-urlencoded"
        && bytes.iter().filter(|&&b| b == b'&').count() < 8192
    {
        for (_, s) in url::form_urlencoded::parse(bytes) {
            if wanted.contains(s.as_ref()) {
                values.insert(s.into_owned());
            }
        }
    }
    (values, id)
}

pub(super) struct Exchange {
    version: String,
    started: usize,
    settled: usize,
    write: bool,
    get: bool,
    ok: bool,
    sent: Values,
    received: Values,
    target: Option<String>,
    id: Option<String>,
    receipt: Value,
}

pub(super) struct Capture<'a> {
    pub request: &'a Request,
    pub reply: &'a Reply,
    pub body: &'a [u8],
    pub response: &'a [u8],
    pub started: usize,
    pub settled: usize,
}

pub(super) struct Witness {
    allowed: Values,
    history: Vec<Exchange>,
    checks: Vec<Value>,
    page: Option<String>,
}

impl Witness {
    pub fn new(scenario: &Scenario) -> Self {
        let allowed = (0..scenario.count())
            .filter_map(|n| scenario.call(n))
            .filter(|(_, _, req)| !req.is_empty())
            .flat_map(|(tool, args, _)| expected(tool, args))
            .collect();
        Self {
            allowed,
            history: Vec::new(),
            checks: vec![],
            page: None,
        }
    }
    pub fn enter(&mut self, bytes: &[u8]) {
        self.page = Some(hash(bytes));
    }

    pub fn observe(&mut self, capture: Capture) {
        let Capture {
            request,
            reply,
            body,
            response,
            started,
            settled,
        } = capture;
        let (sent, key) = data(body, &request.content_type, &self.allowed);
        let (received, mut id) = data(response, &reply.content_type, &self.allowed);
        let write = matches!(request.method.as_str(), "POST" | "PUT" | "PATCH");
        let get = request.method == "GET";
        let target = match request.method.as_str() {
            "PUT" | "PATCH" => {
                let different = id.is_some() && key.is_some() && key != id;
                id = id.or(key);
                (!different).then(|| {
                    if reply.location.is_empty() {
                        request.path.clone()
                    } else {
                        reply.location.clone()
                    }
                })
            }
            "POST" if !reply.location.is_empty() => Some(reply.location.clone()),
            "POST" => id.as_ref().map(|s| {
                format!(
                    "{}/{}",
                    request
                        .path
                        .split('?')
                        .next()
                        .unwrap_or("")
                        .trim_end_matches('/'),
                    utf8_percent_encode(s, QUOTE)
                )
            }),
            _ => None,
        };
        let version = hash(&request.path);
        let receipt = json!({"sequence":reply.sequence,"method":request.method,"path_digest":version,
            "request_digest":hash(body),"response_digest":hash(response),"status":reply.status,
            "started_step":started,"settled_step":settled});
        self.history.push(Exchange {
            version,
            started,
            settled,
            write,
            get,
            ok: (200..300).contains(&reply.status),
            target: target.map(hash),
            id: id.map(hash),
            receipt,
            sent,
            received,
        });
    }

    pub fn assertion(
        &mut self,
        scenario: &Scenario,
        index: usize,
        success: bool,
    ) -> Option<&'static str> {
        let step = index.checked_sub(1)?;
        let (tool, args, requirement) = scenario.call(step)?;
        if self.page.is_none() || requirement.is_empty() {
            return None;
        }
        let values = expected(tool, args);
        if values.is_empty() {
            return None;
        }
        let mut first = None;
        let mut navigation = vec![];
        for position in 0..=step {
            let (kind, _, _) = scenario.call(position)?;
            match kind {
                "browser_evaluate" | "browser_add_init_script" | "browser_verify_expression" => {
                    return None;
                }
                "browser_click" | "browser_tap" | "browser_press_key" | "browser_type"
                | "browser_fill_form" => {
                    first.get_or_insert(position + 1);
                }
                "browser_reload" | "browser_navigate" => navigation.push(position + 1),
                _ => {}
            }
        }
        let first = first?;
        let n = self
            .history
            .iter()
            .rposition(|e| e.write && e.started >= first && e.settled <= index)?;
        let write = &self.history[n];
        let later = || {
            self.history[n + 1..].iter().rev().filter(|e| {
                e.get
                    && e.settled <= index
                    && navigation
                        .iter()
                        .any(|&nav| nav > write.settled && nav <= e.started)
            })
        };
        let read = later()
            .find(|e| write.target.as_ref() == Some(&e.version))
            .or_else(|| later().next())?;
        let confirmed = values.is_subset(&write.sent) && values.is_subset(&read.received);
        let same = write.target.as_ref() == Some(&read.version)
            && (write.id.is_none() || read.id.is_none() || write.id == read.id);
        let passed = success && confirmed && same && write.ok && read.ok;
        self.checks.push(json!({"requirement":requirement,"browser_step":step,
            "status":if passed{"passed"}else{"failed"},"value_confirmed":confirmed,"resource_confirmed":same,
            "write":write.receipt,"read":read.receipt}));
        if passed || !success {
            return None;
        }
        if !write.ok || !read.ok {
            return Some("The service did not confirm both saving and reopening the record.");
        }
        if !same {
            return Some("The page did not reopen the resource identified by the service.");
        }
        Some("The submitted and reopened values do not confirm the visible assertion.")
    }

    pub fn receipt(&self, service: &Service, source: &Value) -> Value {
        json!({"source":source,"service_entry":service.entry_path,"page_digest":self.page,
            "mount":service.mount,"checks":self.checks})
    }
}
