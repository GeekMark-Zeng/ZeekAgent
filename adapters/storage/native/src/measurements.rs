//! Opt-in, bounded commit timings. A reader takes the buffer in constant
//! time. Sorting and aggregation run off the writer thread.
use crate::Timings;
use serde_json::{Value, json};
use std::sync::Mutex;

#[derive(Default)]
struct Batch {
    entries: Vec<[u64; 4]>,
    dropped: u64,
}
#[derive(Default)]
pub struct WriteSample {
    data: Mutex<Batch>,
}

fn distribution(mut times: Vec<u64>) -> Value {
    if times.is_empty() {
        return json!({"samples":0});
    }
    times.sort_unstable();
    let n = times.len();
    let ms = |v: u64| v as f64 / 1000.0;
    let rank = |p: usize| ms(times[(p * n).div_ceil(100) - 1]);
    json!({"samples":n,"p50_ms":rank(50),"p95_ms":rank(95),"p99_ms":rank(99),
        "max_ms":rank(100),"total_ms":ms(times.iter().copied().fold(0,u64::saturating_add))})
}

impl WriteSample {
    pub(super) fn push(&self, times: &Timings) {
        let mut batch = self.data.lock().unwrap_or_else(|e| e.into_inner());
        if batch.entries.len() >= 65536 {
            batch.dropped = batch.dropped.saturating_add(1);
            return;
        }
        batch.entries.push(
            [times.queued, times.lock_wait, times.held, times.commit]
                .map(|d| u64::try_from(d.as_micros()).unwrap_or(u64::MAX)),
        );
    }

    pub fn take(&self) -> Value {
        let batch = std::mem::take(&mut *self.data.lock().unwrap_or_else(|e| e.into_inner()));
        let mut data = json!({"dropped":batch.dropped});
        for (i, key) in [
            "writer_queue",
            "sqlite_lock",
            "business_transaction",
            "commit",
        ]
        .iter()
        .enumerate()
        {
            data[*key] = distribution(batch.entries.iter().map(|row| row[i]).collect());
        }
        data
    }
}
