//! A routing request carries only the frozen goal and candidate labels. Only the selected
//! leaf receives the original model request through its own transport and authorization.
use super::*;

impl<A: Authority> Client<A> {
    pub(super) async fn select_leaf(
        &self,
        invocation: &Invocation,
        ordinal: u32,
        request: &ModelRequest,
        cancel: &Cancellation,
    ) -> Result<&Binding> {
        if ordinal > 3 || self.binding.dependencies().is_empty() {
            return Err(ConfigError::Identity.into());
        }
        let payload = payload::prepare(&self.binding, request)?;
        let operation = Operation {
            purpose: Purpose::Inference,
            ordinal,
            method: reqwest::Method::POST,
            target: payload.url,
            body: serde_json::to_vec(&payload.body)
                .map_err(|_| RequestError::before(Failure::Encoding))?,
            accept: "application/json",
        };
        let (decision, receipt) = self
            .submit(invocation, operation, cancel)
            .await?
            .document(cancel)
            .await?;
        let reject = || receipt.error(Outcome::Received, Failure::InvalidResponse);
        if !decision["error"].is_null()
            || !decision["tool_id"].is_null()
            || !decision["params"].is_null()
                && !decision["params"].as_object().is_some_and(|p| p.is_empty())
        {
            return Err(reject());
        }
        let selected = decision["model_id"].as_str().ok_or_else(reject)?;
        self.binding.dependencies().get(selected).ok_or_else(reject)
    }
}
