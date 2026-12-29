//! Low-level text and terminal processing shared by the NymCode controller.
//! No provider, project execution or persistence dependencies.
mod disclosure;
pub mod editor;
pub mod problem;
pub mod projection;
pub mod terminal;

pub use disclosure::{Screen, safe_text};

/// Largest complete source file in a selected workspace, in bytes.
pub const FILE_CAP: usize = 128 * 1024;
