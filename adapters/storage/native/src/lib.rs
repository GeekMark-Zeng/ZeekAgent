//! Bounded SQLite transactions owned by a single writer.
#![forbid(unsafe_code)]

mod writer;

pub use writer::{CommitSignal, Committed, DatabaseError, Timings, Writer};
