use serde_json::{Value, json};

use super::{
    Authority, Cancellation, Client, Exchange, Failure, Invocation, Outcome, Purpose, Receipt,
    RequestError, Result, transfer::Operation,
};
use crate::{
    Completion, ConfigError, Message, ModelRequest, OutputFormat, Parameter, ToolDefinition, Usage,
    binding::endpoint, payload::target::append,
};

pub struct Probe {
    pub valid: bool,
    pub usage: Usage,
    pub receipts: Vec<Receipt>,
    pub diagnostics: Vec<Value>,
}

pub struct Embeddings {
    pub vectors: Vec<Vec<f64>>,
    pub usage: Usage,
    pub receipt: Receipt,
}

fn add(left: Option<u64>, right: Option<u64>) -> Option<u64> {
    left?.checked_add(right?)
}

fn merge(left: &Usage, right: &Usage) -> Usage {
    Usage {
        input_tokens: add(left.input_tokens, right.input_tokens),
        output_tokens: add(left.output_tokens, right.output_tokens),
        total_tokens: add(left.total_tokens, right.total_tokens),
        cache_read_tokens: add(left.cache_read_tokens, right.cache_read_tokens),
        cache_write_tokens: add(left.cache_write_tokens, right.cache_write_tokens),
        reasoning_tokens: add(left.reasoning_tokens, right.reasoning_tokens),
    }
}

impl Probe {
    fn observe(&mut self, item: &Exchange) -> bool {
        self.usage = if self.receipts.is_empty() {
            item.response.usage.clone()
        } else {
            merge(&self.usage, &item.response.usage)
        };
        self.receipts.push(item.receipt.clone());
        matches!(item.response.completion, Completion::Completed { .. })
    }

    fn info(&mut self, code: &str, message: &str) {
        self.diagnostics
            .push(json!({"code":code,"message":message,"severity":"info"}));
    }

    fn failed(mut self, stage: &str) -> Self {
        self.valid = false;
        self.diagnostics.push(json!({
            "code":"model_capability_unsupported","message":"The configured provider did not complete the required probe.",
            "severity":"error","details":{"stage":stage},
        }));
        self
    }
}

impl<A: Authority> Client<A> {
    pub async fn embed(
        &self,
        invocation: &Invocation,
        inputs: &[String],
        cancel: &Cancellation,
    ) -> Result<Embeddings> {
        invocation.validate(&self.binding)?;
        let profile = self
            .binding
            .definition()
            .embedding()
            .ok_or(ConfigError::Profile)?;
        if inputs.is_empty() {
            return Err(ConfigError::Definition.into());
        }
        let mut body = json!({"model":profile.model,"input":inputs,"encoding_format":"float"});
        if let Some(dimensions) = profile.request_dimensions {
            body["dimensions"] = json!(dimensions);
        }
        let operation = Operation {
            purpose: Purpose::Embedding,
            ordinal: 0,
            method: reqwest::Method::POST,
            target: append(&endpoint(&profile.base_url)?, "/embeddings")?,
            body: serde_json::to_vec(&body).map_err(|_| RequestError::before(Failure::Encoding))?,
            accept: "application/json",
        };
        let (document, receipt) = self
            .submit(invocation, operation, cancel)
            .await?
            .document(cancel)
            .await?;
        let invalid = || receipt.error(Outcome::Received, Failure::InvalidResponse);
        if !document["error"].is_null() {
            return Err(invalid());
        }
        let data = document["data"]
            .as_array()
            .filter(|items| items.len() == inputs.len())
            .ok_or_else(invalid)?;
        let mut vectors = Vec::with_capacity(data.len());
        for (index, item) in data.iter().enumerate() {
            if item["index"].as_u64() != Some(index as u64) {
                return Err(invalid());
            }
            let vector = item["embedding"]
                .as_array()
                .filter(|v| v.len() == profile.dimensions as usize)
                .ok_or_else(invalid)?;
            vectors.push(
                vector
                    .iter()
                    .map(|n| n.as_f64().filter(|x| x.is_finite()).ok_or_else(invalid))
                    .collect::<Result<Vec<_>>>()?,
            );
        }
        let count = |field: &str| match &document["usage"][field] {
            Value::Null => Ok(None),
            v => v.as_u64().map(Some).ok_or_else(invalid),
        };
        let usage = Usage {
            input_tokens: count("prompt_tokens")?,
            output_tokens: Some(0),
            total_tokens: count("total_tokens")?,
            ..Usage::default()
        };
        Ok(Embeddings {
            vectors,
            usage,
            receipt,
        })
    }

    /// The explicit settings probe exercises the same authorized route as ordinary calls.
    /// The only simulated tool is a local constant. It never invokes the runtime or a user tool.
    pub async fn test(
        &self,
        invocation: &Invocation,
        embedding: bool,
        cancel: &Cancellation,
    ) -> Result<Probe> {
        if embedding {
            let result = self
                .embed(invocation, &["ZeekAgent connection test.".into()], cancel)
                .await?;
            return Ok(Probe {
                valid: true,
                usage: result.usage,
                receipts: vec![result.receipt],
                diagnostics: vec![],
            });
        }
        let model = self.binding.model().ok_or(ConfigError::Profile)?;
        let route = self.binding.definition().route();
        let mut report = Probe {
            valid: true,
            usage: Usage::default(),
            receipts: vec![],
            diagnostics: vec![],
        };
        let chat = ModelRequest::chat(vec![Message::user("Reply with OK.")]);
        let first = self
            .generate_part(invocation, 0, &chat, &[], None, cancel)
            .await?;
        if !report.observe(&first)
            || first.response.text.trim().is_empty()
            || !first.response.tool_calls().is_empty()
        {
            return Ok(report.failed("chat"));
        }
        report.info("provider_chat_verified", "Text output verified.");
        if model.tool_calling {
            const PROBE: &str = "provider_capability_probe";
            let prompt =
                Message::user("Call provider_capability_probe exactly once with no arguments.");
            let mut request = ModelRequest::chat(vec![prompt.clone()]);
            request.tools.push(ToolDefinition {
                name: PROBE.into(),
                description: "Return the local constant OK. This probe has no external effects."
                    .into(),
                parameters: json!({"type":"object","properties":{},"additionalProperties":false})
                    .as_object()
                    .unwrap()
                    .clone(),
                strict: Parameter::Omitted,
            });
            let called = self
                .generate_part(invocation, 1, &request, &[], None, cancel)
                .await?;
            if !report.observe(&called) {
                return Ok(report.failed("tool_call"));
            }
            let [call] = called.response.tool_calls() else {
                return Ok(report.failed("tool_call"));
            };
            if call.name != PROBE || !call.arguments.is_empty() {
                return Ok(report.failed("tool_call"));
            }
            let continued = ModelRequest::chat(vec![
                prompt,
                Message::Assistant {
                    text: called.response.text.clone(),
                    calls: vec![call.clone()],
                },
                Message::Tool {
                    call_id: call.call_id.clone(),
                    content: vec!["OK".into()],
                    failed: false,
                },
                Message::user("The probe is complete. Reply with OK without further tool calls."),
            ]);
            let prior = called.continuation.iter().collect::<Vec<_>>();
            let answer = self
                .generate_part(invocation, 2, &continued, &prior, None, cancel)
                .await?;
            if !report.observe(&answer)
                || answer.response.text.trim().is_empty()
                || !answer.response.tool_calls().is_empty()
            {
                return Ok(report.failed("tool_continuation"));
            }
            report.info(
                "provider_tool_continuation_verified",
                "Tool calling and continuation verified.",
            );
        }

        let mut structured = ModelRequest::chat(vec![Message::user(
            r#"Return JSON with status equal to "ok"."#,
        )]);
        structured.output = if model.structured_output && route.native_schema {
            OutputFormat::Schema {
                name: "ProbeReply".into(),
                schema:
                    json!({"type":"object","properties":{"status":{"type":"string","enum":["ok"]}},
                    "required":["status"],"additionalProperties":false})
                    .as_object()
                    .unwrap()
                    .clone(),
                strict: Parameter::Omitted,
            }
        } else if route.json_mode {
            OutputFormat::Json
        } else {
            OutputFormat::Text
        };
        let ordinal = report.receipts.len() as u32;
        let last = self
            .generate_part(invocation, ordinal, &structured, &[], None, cancel)
            .await?;
        if !report.observe(&last)
            || !last.response.tool_calls().is_empty()
            || crate::json::parse(&last.response.text).ok() != Some(json!({"status":"ok"}))
        {
            return Ok(report.failed("structured_output"));
        }
        report.info(
            "provider_structure_verified",
            "Structured output passed local schema validation.",
        );
        Ok(report)
    }
}
