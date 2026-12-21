//! Byte-oriented event framing. UTF-8, CRLF and JSON tokens can all cross transport chunks.

use crate::DecodeError;

/// Decompressed transport guards, independent of the request's model output allowance.
#[derive(Clone, Copy, Debug)]
pub struct StreamLimits {
    pub max_bytes: usize,
    pub max_event_bytes: usize,
    pub max_events: usize,
}

impl Default for StreamLimits {
    fn default() -> Self {
        Self {
            max_bytes: 512 * 1024 * 1024,
            max_event_bytes: 16 * 1024 * 1024,
            max_events: 1024 * 1024,
        }
    }
}

#[derive(Default)]
pub(crate) struct Sse {
    limits: StreamLimits,
    line: Vec<u8>,
    name: String,
    data: String,
    read: usize,
    event_bytes: usize,
    events: usize,
    started: bool,
    after_cr: bool,
    failure: Option<DecodeError>,
}

impl Sse {
    pub fn new(limits: StreamLimits) -> Self {
        Self {
            limits,
            ..Self::default()
        }
    }

    pub fn push(
        &mut self,
        bytes: &[u8],
        on_frame: impl FnMut(&str, &str) -> Result<(), DecodeError>,
    ) -> Result<(), DecodeError> {
        if let Some(error) = self.failure {
            return Err(error);
        }
        let result = self.read_frames(bytes, on_frame);
        self.failure = result.err();
        result
    }

    fn read_frames(
        &mut self,
        bytes: &[u8],
        mut on_frame: impl FnMut(&str, &str) -> Result<(), DecodeError>,
    ) -> Result<(), DecodeError> {
        self.read = self
            .read
            .checked_add(bytes.len())
            .ok_or(DecodeError::Limit)?;
        if self.read > self.limits.max_bytes {
            return Err(DecodeError::Limit);
        }
        for &byte in bytes {
            if std::mem::take(&mut self.after_cr) && byte == b'\n' {
                continue;
            }
            if !matches!(byte, b'\r' | b'\n') {
                self.event_bytes += 1;
                if self.event_bytes > self.limits.max_event_bytes {
                    return Err(DecodeError::Limit);
                }
                self.line.push(byte);
                continue;
            }
            self.after_cr = byte == b'\r';
            let mut line = std::str::from_utf8(&self.line).map_err(|_| DecodeError::Encoding)?;
            if !self.started {
                line = line.strip_prefix('\u{feff}').unwrap_or(line);
                self.started = true;
            }
            if line.is_empty() {
                if let Some(data) = self.data.strip_suffix('\n') {
                    self.events += 1;
                    if self.events > self.limits.max_events {
                        return Err(DecodeError::Limit);
                    }
                    on_frame(&self.name, data)?;
                }
                self.name.clear();
                self.data.clear();
                self.event_bytes = 0;
            } else {
                let (field, value) = line.split_once(':').unwrap_or((line, ""));
                let value = value.strip_prefix(' ').unwrap_or(value);
                match field {
                    "data" => {
                        self.data.push_str(value);
                        self.data.push('\n');
                    }
                    "event" => {
                        self.name.clear();
                        self.name.push_str(value);
                    }
                    _ => {} // Keep-alives and SSE reconnection metadata have no model semantics.
                }
            }
            self.line.clear();
        }
        Ok(())
    }

    pub fn finish(self) -> Result<(), DecodeError> {
        if let Some(error) = self.failure {
            Err(error)
        } else if !self.line.is_empty() || !self.data.is_empty() || !self.name.is_empty() {
            Err(DecodeError::Interrupted)
        } else {
            Ok(())
        }
    }
}
