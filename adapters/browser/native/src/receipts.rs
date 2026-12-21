//! Receipt admission is independent of HTTP waiter lifetimes. Deliver an
//! intent once and allow a retry only for the exact same frame.
use std::collections::BTreeMap;

use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::{mpsc, watch};

use crate::{Error, Result, assets::is_hex};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Frame {
    pub sequence: u16,
    pub kind: String,
    pub payload: Value,
    #[serde(skip)]
    pub digest: [u8; 32],
}

impl Frame {
    pub fn new(value: Value) -> Result<Self> {
        let bytes = serde_json::to_vec(&value).map_err(|_| Error::Invalid)?;
        if bytes.len() > 2 * 1024 * 1024 {
            return Err(Error::Invalid);
        }
        let mut frame: Self = serde_json::from_value(value).map_err(|_| Error::Invalid)?;
        if !(1..=8192).contains(&frame.sequence)
            || !frame.payload.is_object()
            || !matches!(
                frame.kind.as_str(),
                "ready"
                    | "intent"
                    | "artifact"
                    | "step"
                    | "fatal"
                    | "takeover"
                    | "intervened"
                    | "done"
            )
        {
            return Err(Error::Invalid);
        }
        frame.digest = Sha256::digest(&bytes).into();
        Ok(frame)
    }
}

type Receiver = watch::Receiver<Option<Value>>;

pub(crate) struct Completed {
    pub id: String,
    sequence: u16,
    digest: [u8; 32],
    ack: Value,
}

impl Completed {
    pub fn retry(&self, report: &Frame) -> Result<Value> {
        if self.sequence != report.sequence || self.digest != report.digest {
            return Err(Error::Conflict);
        }
        Ok(self.ack.clone())
    }
}

pub(crate) struct Delivery {
    pub frame: Frame,
    reply: watch::Sender<Option<Value>>,
}

impl Delivery {
    pub fn acknowledge(self, value: Value) {
        self.reply.send_replace(Some(value));
    }

    pub fn terminal(self, id: &str, value: Value) -> Completed {
        let saved = Completed {
            id: id.into(),
            digest: self.frame.digest,
            sequence: self.frame.sequence,
            ack: value.clone(),
        };
        self.acknowledge(value);
        saved
    }
}

pub(crate) struct Admission {
    attempt: Option<String>,
    declined: bool,
    queue: mpsc::Sender<Delivery>,
    receipts: BTreeMap<u16, ([u8; 32], Receiver)>,
}

impl Admission {
    pub fn new(queue: mpsc::Sender<Delivery>) -> Self {
        Self {
            attempt: None,
            declined: false,
            queue,
            receipts: BTreeMap::new(),
        }
    }

    pub fn claim(&mut self, attempt: &str) -> Result<()> {
        if !is_hex(attempt, 32) {
            return Err(Error::Invalid);
        }
        if self.declined || self.attempt.is_some() {
            return Err(Error::Conflict);
        }
        self.attempt = Some(attempt.to_owned());
        Ok(())
    }

    pub fn decline(&mut self, attempt: &str) -> Result<Receiver> {
        if self.declined
            || !is_hex(attempt, 32)
            || self
                .attempt
                .as_deref()
                .is_some_and(|active| active != attempt)
            || !self.receipts.is_empty()
        {
            return Err(Error::Denied);
        }
        // Revoke a lost assignment before the desktop starts a page. Only
        // this broker may synthesize the claim failure.
        let frame = Frame::new(json!({
            "sequence":1,"kind":"fatal",
            "payload":{"phase":"preparation","error":"The desktop did not receive the assignment. No page started."}
        }))?;
        let reply = self.enqueue(frame)?;
        self.declined = true;
        Ok(reply)
    }

    pub fn submit(&mut self, frame: Frame) -> Result<Receiver> {
        if self.declined || self.attempt.is_none() {
            return Err(Error::Denied);
        }
        self.enqueue(frame)
    }

    fn enqueue(&mut self, frame: Frame) -> Result<Receiver> {
        let sequence = frame.sequence;
        let digest = frame.digest;
        if let Some((previous, receipt)) = self.receipts.get(&sequence) {
            if *previous != digest {
                return Err(Error::Conflict);
            }
            return Ok(receipt.clone());
        }
        if sequence as usize != self.receipts.len() + 1 {
            return Err(Error::Conflict);
        }
        let (reply, receiver) = watch::channel(None);
        self.queue
            .try_send(Delivery { frame, reply })
            .map_err(|err| match err {
                mpsc::error::TrySendError::Full(_) => Error::Busy,
                mpsc::error::TrySendError::Closed(_) => Error::Denied,
            })?;
        self.receipts.insert(sequence, (digest, receiver.clone()));
        Ok(receiver)
    }
}

pub(crate) async fn receive(mut waiter: Receiver) -> Result<Value> {
    waiter
        .wait_for(|ack| ack.is_some())
        .await
        .map_err(|_| Error::Denied)?
        .clone()
        .ok_or(Error::Denied)
}
