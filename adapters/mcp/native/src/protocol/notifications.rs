//! Subscription events are scoped to one stream. Listening requests use a
//! string ID so they never alias a numbered tools/list or tools/call reply.
use super::*;

const SUBSCRIPTION: &str = "io.modelcontextprotocol/subscriptionId";
const LISTENER: &str = "listen-1";

#[derive(Default)]
pub(super) struct Notices {
    subscribed: bool,
    pending: Option<Value>,
    lost: bool,
    pending_call: Option<u64>,
    cancelled: BTreeSet<u64>,
}

impl Notices {
    pub(super) fn sent(&mut self, id: u64) {
        self.pending_call = Some(id);
    }

    pub(super) fn finished(&mut self) {
        self.pending_call = None;
    }

    pub(super) fn late_reply(&mut self, value: &Value) -> bool {
        value.get("method").is_none()
            && value.get("result").is_some() != value.get("error").is_some()
            && value["id"]
                .as_u64()
                .is_some_and(|id| self.cancelled.remove(&id))
    }

    pub(super) fn validate(&mut self, value: &Value) -> Result<()> {
        if !self.subscribed {
            return Ok(());
        }
        let params = &value["params"];
        let method = value["method"].as_str();
        if (method == Some("notifications/tools/list_changed")
            && params["_meta"][SUBSCRIPTION] != LISTENER)
            || (method == Some("notifications/cancelled") && params["requestId"] == LISTENER)
            || method == Some("notifications/subscriptions/acknowledged")
            || value["id"] == LISTENER
        {
            self.lost = true;
            return Err(Error::Protocol);
        }
        Ok(())
    }
}

impl Session {
    pub fn cancellable(&self) -> bool {
        self.notices.pending_call == Some(self.sequence) && !self.notices.lost
    }

    /// A legacy SSE peer accepted the POST but its result is still pending.
    /// The cancellation is a one-way signal, never evidence of nonexecution.
    pub async fn cancel_pending(&mut self) -> Result<()> {
        if !self.cancellable() {
            return Err(Error::Authority);
        }
        if self.notices.cancelled.len() >= NOTIFICATIONS {
            self.notices.lost = true;
            return Err(Error::Limit);
        }
        self.notices.finished();
        self.notices.cancelled.insert(self.sequence);
        self.channel
            .send(json!({
                "jsonrpc":"2.0","method":"notifications/cancelled",
                "params":{"requestId":self.sequence,"reason":"Cancelled by the user."}
            }))
            .await
    }

    pub(super) async fn subscribe(&mut self) -> Result<()> {
        let filter = json!({"toolsListChanged":true});
        let mut params = json!({"notifications":filter});
        discovery::stamp(&mut params);
        let request =
            json!({"jsonrpc":"2.0","id":LISTENER,"method":"subscriptions/listen","params":params});
        let ack = self.channel.listen(request).await?;
        message(&ack)?;
        if ack["method"] != "notifications/subscriptions/acknowledged"
            || ack["params"]["_meta"][SUBSCRIPTION] != LISTENER
            || ack["params"]["notifications"] != filter
            || ["id", "result", "error"]
                .iter()
                .any(|key| ack.get(*key).is_some())
            || !self.channel.background()
        {
            return Err(Error::Unsupported);
        }
        self.notices.subscribed = true;
        Ok(())
    }

    pub fn background(&self) -> bool {
        self.channel.background()
    }

    /// Read only already available messages while the channel is idle. The
    /// owner rechecks authorization before responding or refreshing tools.
    pub fn pending_notice(&mut self) -> bool {
        if self.changed || self.notices.lost || self.notices.pending.is_some() {
            return true;
        }
        match self.channel.try_receive() {
            Ok(Some(value)) => self.notices.pending = Some(value),
            Ok(None) => return false,
            Err(_) => self.notices.lost = true,
        }
        true
    }

    pub async fn process_notices(&mut self) -> Result<bool> {
        if self.notices.lost {
            return Err(Error::Transport);
        }
        for _ in 0..NOTIFICATIONS {
            let next = match self.notices.pending.take() {
                Some(value) => Some(value),
                None => self.channel.try_receive()?,
            };
            let Some(value) = next else {
                return Ok(self.changed);
            };
            message(&value)?;
            if self.notices.late_reply(&value) {
                continue;
            }
            if value.get("method").is_none() || self.protocol == MODERN && value.get("id").is_some()
            {
                self.notices.lost = true;
                return Err(Error::Protocol);
            }
            self.signal(&value).await?;
        }
        self.notices.lost = true;
        Err(Error::Limit)
    }
}
