//! Shared Windows ownership primitives for Studio's two private process trees.
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(windows)]
pub mod owner;
