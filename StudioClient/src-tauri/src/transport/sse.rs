use super::ClientError;

#[derive(Debug, Default, Clone, PartialEq)]
pub struct SseFrame {
    pub id: Option<String>,
    pub event: Option<String>,
    pub data: String,
    pub retry_ms: Option<u64>,
}
#[derive(Default)]
pub struct SseDecoder {
    pending: Vec<u8>,
    frame: SseFrame,
    data_lines: Vec<String>,
    started: bool,
    frame_bytes: usize,
}
impl SseDecoder {
    pub fn push(&mut self, bytes: &[u8]) -> Result<Vec<SseFrame>, ClientError> {
        self.pending.extend_from_slice(bytes);
        if self.pending.len() + self.frame_bytes > 4 * 1024 * 1024 {
            return Err(ClientError::new(
                "sse_frame_too_large",
                "The service event exceeds the stream frame limit.",
            ));
        }
        let mut result = Vec::new();
        while let Some(end) = self.pending.iter().position(|b| *b == b'\n' || *b == b'\r') {
            if self.pending[end] == b'\r' && end + 1 == self.pending.len() {
                break;
            }
            let count = if self.pending[end] == b'\r' && self.pending.get(end + 1) == Some(&b'\n') {
                2
            } else {
                1
            };
            let raw = self.pending.drain(..end + count).collect::<Vec<_>>();
            let mut line = std::str::from_utf8(&raw[..end])
                .map_err(|_| ClientError::new("invalid_sse", "Invalid UTF-8 in service event."))?;
            if !self.started {
                line = line.trim_start_matches('\u{feff}');
                self.started = true;
            }
            if line.is_empty() {
                if !self.data_lines.is_empty() {
                    self.frame.data = self.data_lines.join("\n");
                    result.push(std::mem::take(&mut self.frame));
                } else {
                    self.frame = SseFrame::default();
                }
                self.data_lines.clear();
                self.frame_bytes = 0;
                continue;
            }
            self.frame_bytes += raw.len();
            if line.starts_with(':') {
                continue;
            }
            let (field, value) = line.split_once(':').unwrap_or((line, ""));
            let value = value.strip_prefix(' ').unwrap_or(value);
            match field {
                "data" => self.data_lines.push(value.into()),
                "id" if !value.contains('\0') => self.frame.id = Some(value.into()),
                "event" => self.frame.event = Some(value.into()),
                "retry" if value.bytes().all(|b| b.is_ascii_digit()) => {
                    self.frame.retry_ms = value.parse().ok()
                }
                _ => {}
            }
        }
        Ok(result)
    }
}
