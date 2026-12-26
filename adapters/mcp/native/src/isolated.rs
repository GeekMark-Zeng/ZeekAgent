//! Translate container transport events into the MCP protocol boundary.
use super::{Channel, Error, Pending, Result};
use serde_json::Value;
use zeekagent_containers::{Error as ContainerError, Transport};

impl From<ContainerError> for Error {
    fn from(value: ContainerError) -> Self {
        match value {
            ContainerError::Authority => Self::Authority,
            ContainerError::Definition => Self::Definition,
            ContainerError::Limit => Self::Limit,
            ContainerError::Protocol => Self::Protocol,
            ContainerError::Timeout => Self::Timeout,
            ContainerError::Transport => Self::Transport,
            ContainerError::Unsupported => Self::Unsupported,
        }
    }
}

impl Channel for Transport {
    fn background(&self) -> bool {
        true
    }

    fn try_receive(&mut self) -> Result<Option<Value>> {
        self.try_receive().map_err(Into::into)
    }

    fn available(&self) -> bool {
        self.available()
    }

    fn discover_first(&self) -> bool {
        true
    }

    fn send(&mut self, message: Value) -> Pending<'_, ()> {
        Box::pin(async move { self.send(message).await.map_err(Into::into) })
    }

    fn receive(&mut self) -> Pending<'_, Value> {
        Box::pin(async move { self.receive().await.map_err(Into::into) })
    }

    fn abort(&mut self) -> Pending<'_, ()> {
        Box::pin(async move { self.abort().await.map_err(Into::into) })
    }
}
