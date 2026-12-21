//! Fixed service endpoints. No redirect, endpoint override or user-supplied
//! authorization header is accepted with a search credential.
use super::*;
use reqwest::{Client, RequestBuilder, header};
use zeroize::Zeroizing;

#[derive(Clone, Copy, serde::Serialize, serde::Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Provider {
    Tavily,
    Brave,
}

impl Provider {
    fn endpoint(self) -> &'static str {
        match self {
            Self::Tavily => "https://api.tavily.com/search",
            Self::Brave => "https://api.search.brave.com/res/v1/web/search",
        }
    }
}

#[derive(Clone, PartialEq, Eq, serde::Serialize)]
pub struct Search {
    pub provider: Provider,
    pub credential_id: String,
    pub revision: u64,
    pub configured: bool,
}

#[derive(Clone)]
pub(super) struct Query {
    pub search: Search,
    pub text: String,
    pub count: usize,
}

impl Query {
    pub(super) fn parse(search: Search, arguments: &Value) -> Result<Self> {
        let text = arguments["query"].as_str().ok_or(Error::Arguments)?;
        let count = match arguments.get("max_results") {
            None => 5,
            Some(v) => v
                .as_u64()
                .filter(|n| (1..=20).contains(n))
                .ok_or(Error::Arguments)? as usize,
        };
        if text.trim().is_empty()
            || text.chars().count() > 600
            || text.split_whitespace().count() > 75
            || search.credential_id.is_empty()
            || search.revision == 0
        {
            return Err(Error::Arguments);
        }
        Ok(Self {
            search,
            text: text.into(),
            count,
        })
    }
    pub(super) fn endpoint(&self) -> Result<Url> {
        address::normalize(self.search.provider.endpoint())
    }
    pub(super) fn request(&self, client: &Client, token: &str) -> Result<RequestBuilder> {
        if token.trim().is_empty() || token.chars().any(|c| c.is_control()) {
            return Err(Error::Denied);
        }
        let mut uri = self.endpoint()?;
        let mut header = header::HeaderValue::from_str(token).map_err(|_| Error::Denied)?;
        header.set_sensitive(true);
        let request = match self.search.provider {
            Provider::Tavily => {
                let bearer = Zeroizing::new(format!("Bearer {token}"));
                let mut auth = header::HeaderValue::from_str(&bearer).map_err(|_| Error::Denied)?;
                auth.set_sensitive(true);
                client.post(uri).header(header::AUTHORIZATION, auth).json(
                    &json!({"query":self.text,"max_results":self.count,"search_depth":"basic",
                        "include_images":false,"include_answer":false,"include_raw_content":false,
                        "include_usage":true}),
                )
            }
            Provider::Brave => {
                uri.query_pairs_mut()
                    .append_pair("q", &self.text)
                    .append_pair("count", &self.count.to_string())
                    .append_pair("text_decorations", "false");
                client.get(uri).header("X-Subscription-Token", header)
            }
        };
        Ok(request.header(header::ACCEPT, "application/json"))
    }
    pub(super) fn parse_reply(&self, data: &[u8], limit: usize, secret: &str) -> Result<Response> {
        let raw = std::str::from_utf8(data).map_err(|_| Error::Protocol)?;
        let value = zeekagent_domain::strict_json(raw).map_err(|_| Error::Protocol)?;
        let mut max_nodes = 100_000usize;
        validate(&value, 0, &mut max_nodes, secret)?;
        if !value.is_object() || value.get("error").is_some() {
            return Err(Error::Protocol);
        }
        let empty = json!([]);
        let source = match self.search.provider {
            Provider::Tavily => &value["results"],
            Provider::Brave => match value.get("web") {
                None => &empty,
                Some(v) if v.is_object() => v.get("results").unwrap_or(&empty),
                _ => return Err(Error::Protocol),
            },
        };
        let rows = source.as_array().ok_or(Error::Protocol)?;
        let mut left = limit;
        let mut preview = Vec::new();
        let mut normalized = Vec::new();
        let mut truncated = false;
        let desc = if self.search.provider == Provider::Tavily {
            "content"
        } else {
            "description"
        };
        for row in rows {
            let source = row["url"].as_str().ok_or(Error::Protocol)?;
            let href = address::normalize(source).map_err(|_| Error::Protocol)?;
            let title = row["title"].as_str().unwrap_or("");
            let content = row[desc].as_str().unwrap_or("");
            if self.search.provider == Provider::Brave {
                normalized.push(json!({"url":source,"title":title,"content":content}));
            }
            if preview.len() == self.count || truncated {
                continue;
            }
            let title = title.chars().take(200).collect::<String>();
            let fixed = title.chars().count() + href.as_str().chars().count();
            if fixed > left {
                truncated = true;
                continue;
            }
            left -= fixed;
            let mut words = content.chars();
            let shown = words.by_ref().take(left).collect::<String>();
            left -= shown.chars().count();
            truncated = words.next().is_some();
            preview.push(json!({"url":href.as_str(),"title":title,"content":shown}));
        }
        let credits = value["usage"].get("credits").filter(|v| v.is_number());
        let receipt = json!({"provider":self.search.provider,"query":self.text,"results":preview,
            "result_count":rows.len(),"truncated":truncated||preview.len()<rows.len()||left==0,
            "usage":{"provider":self.search.provider,"credits":credits,"cost_amount":null,"currency":null,
                "request_attempts":1}});
        let artifact = match self.search.provider {
            Provider::Tavily => value,
            Provider::Brave => json!({"query":self.text,"results":normalized,
                "usage":value["usage"],"provider_response":value}),
        };
        Ok(Response {
            value: receipt,
            file: Some(Artifact {
                name: "search.json",
                media: "application/json".into(),
                bytes: serde_json::to_vec(&artifact).map_err(|_| Error::Protocol)?,
            }),
        })
    }
}

fn validate(item: &Value, depth: usize, nodes: &mut usize, secret: &str) -> Result<()> {
    if depth > 64 || *nodes == 0 {
        return Err(Error::Limit);
    }
    *nodes -= 1;
    match item {
        Value::String(v) if v.contains(secret) => return Err(Error::Protocol),
        Value::Object(map) => {
            for (name, value) in map {
                if name.contains(secret) {
                    return Err(Error::Protocol);
                }
                validate(value, depth + 1, nodes, secret)?
            }
        }
        Value::Array(values) => {
            for value in values {
                validate(value, depth + 1, nodes, secret)?
            }
        }
        _ => {}
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    const KEY: &str = "synthetic-secret";
    fn query(provider: Provider) -> Query {
        Query::parse(
            Search {
                provider,
                credential_id: "cred".into(),
                revision: 4,
                configured: true,
            },
            &json!({"query":"held & released","max_results":2}),
        )
        .unwrap()
    }
    #[test]
    fn keys_and_authentication_stay_with_the_exact_search_provider() {
        let client = Client::builder().no_proxy().build().unwrap();
        let brave = query(Provider::Brave)
            .request(&client, KEY)
            .unwrap()
            .build()
            .unwrap();
        assert_eq!(brave.method(), "GET");
        assert_eq!(
            brave.url().as_str(),
            "https://api.search.brave.com/res/v1/web/search?q=held+%26+released&count=2&text_decorations=false"
        );
        assert!(brave.headers()["x-subscription-token"].is_sensitive());
        assert_eq!(brave.headers()["x-subscription-token"], KEY);
        assert!(!brave.headers().contains_key("authorization"));
        let tavily = query(Provider::Tavily)
            .request(&client, KEY)
            .unwrap()
            .build()
            .unwrap();
        assert_eq!(tavily.method(), "POST");
        assert_eq!(tavily.url().as_str(), "https://api.tavily.com/search");
        assert!(tavily.headers()["authorization"].is_sensitive());
        assert_eq!(tavily.headers()["authorization"], format!("Bearer {KEY}"));
        let payload: Value =
            serde_json::from_slice(tavily.body().unwrap().as_bytes().unwrap()).unwrap();
        assert_eq!(payload["max_results"], 2);
        assert_eq!(payload["include_usage"], true);
        assert!(!payload.to_string().contains(KEY))
    }
    #[test]
    fn brave_indexes_web_results_and_retains_the_complete_source() {
        let source = json!({"web":{"results":[{"url":"https://example.test/#part","title":"Title","description":"Example"}]},
            "usage":{"credits":0.5}});
        let result = query(Provider::Brave)
            .parse_reply(&serde_json::to_vec(&source).unwrap(), 100, KEY)
            .unwrap();
        assert_eq!(result.value["usage"]["request_attempts"], 1);
        assert_eq!(result.value["usage"]["credits"], 0.5);
        assert_eq!(
            result.value["results"][0],
            json!({"url":"https://example.test/","title":"Title","content":"Example"})
        );
        let file: Value = serde_json::from_slice(&result.file.unwrap().bytes).unwrap();
        assert_eq!(file["provider_response"], source);
    }
    #[test]
    fn tavily_empty_results_are_valid_and_duplicate_keys_or_echoed_tokens_are_not() {
        let q = query(Provider::Tavily);
        let item = q.parse_reply(br#"{"results":[]}"#, 50, KEY).unwrap();
        assert_eq!(item.value["result_count"], 0);
        for raw in [
            br#"{"results":[],"results":[]}"#.as_slice(),
            br#"{"results":[],"echo":"synthetic-secret"}"#,
            br#"{"results":[{"url":"file:///"}]}"#,
            br#"{"results":[{}]}"#,
        ] {
            assert!(q.parse_reply(raw, 50, KEY).is_err())
        }
    }
}
