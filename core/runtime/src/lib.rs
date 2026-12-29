//! Pure single-agent control. The host supplies trusted observations, performs
//! all I/O, and persists state and the corresponding effect in one transaction.
#![forbid(unsafe_code)]

mod input;
mod shortcuts;
pub use shortcuts::AdviceCache;
mod state;
pub use input::{Access, Input, Intent, Prompt};
pub use state::{Cursor, Error, FORMAT, ReviewPolicy, Step, Transition};
