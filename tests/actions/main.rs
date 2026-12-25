//! CLI integration tests share a single copy of the process fixtures.
#[path = "../common/mod.rs"]
mod common;

mod agent_cli;
mod continuation;
mod follow;
mod guidance;
mod handles;
mod learn;
mod timing;
