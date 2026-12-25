//! CLI integration tests share a single copy of the process fixtures.
#[path = "../common/mod.rs"]
mod common;

mod acceptance;
mod obligations;
mod presence;
mod recipe;
mod recovery;
mod regrade;
mod removal;
mod retention;
mod undo;
mod verify_export;
mod volatile;
mod witness;
