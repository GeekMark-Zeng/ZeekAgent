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
}

impl Notices {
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
