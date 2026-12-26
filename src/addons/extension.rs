//! Named, immutable Code Mode functions. The entire pack is checked before
//! advertising any tool. Its only authority is the caller's current selection.
use super::{Binding, code, slug};
use crate::{
    problem::{Problem, Result, digest},
    source, wire,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    path::{Path, PathBuf},
};

pub(super) const LIMIT: usize = 16 * 1024;
const TOOLS: usize = 8;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Pack {
    schema: String,
    name: String,
    tools: Vec<Function>,
    #[serde(skip)]
    path: PathBuf,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Function {
    name: String,
    description: String,
    program: String,
}

fn invalid() -> Problem {
    Problem::blocked(
        "Select a reviewed bolt.extension/1 JSON file with a unique pack name and 1–8 named Code Mode functions.",
    )
}

impl Pack {
    pub fn open(path: &Path, root: &Path, remaining: usize) -> Result<(Binding, Self)> {
        let path = std::path::absolute(path).map_err(|_| invalid())?;
        let raw = source::trusted_text(&path, root, remaining.min(LIMIT))?;
        source::safe_text(&raw)?;
        let mut pack: Self = wire::parse(raw.as_bytes()).map_err(|_| invalid())?;
        if pack.schema != "bolt.extension/1"
            || !slug(&pack.name)
            || !(1..=TOOLS).contains(&pack.tools.len())
        {
            return Err(invalid());
        }
        let mut names = BTreeSet::new();
        for (index, function) in pack.tools.iter().enumerate() {
            if !slug(&function.name)
                || !names.insert(&function.name)
                || function.description.trim().is_empty()
                || function.description.len() > 320
                || function.description.chars().any(char::is_control)
            {
                return Err(invalid());
            }
            source::safe_text(&function.description)?;
            source::safe_text(&function.program)?;
            code::validate_pack(&function.program, index + 1)?;
        }
        pack.path = path;
        let pin = Binding {
            name: pack.name.clone(),
            bytes: raw.len(),
            id: digest("bolt.extension/1", &[raw.as_bytes()]),
        };
        Ok((pin, pack))
    }

    pub fn current(&self, root: &Path, pin: &Binding) -> Result<()> {
        let raw = source::trusted_text(&self.path, root, LIMIT)?;
        if digest("bolt.extension/1", &[raw.as_bytes()]) != pin.id {
            return Err(super::changed());
        }
        Ok(())
    }

    pub fn find(&self, pack: &str, tool: &str) -> Option<&str> {
        if pack != self.name {
            return None;
        }
        self.tools
            .iter()
            .find(|v| v.name == tool)
            .map(|f| f.program.as_str())
    }

    fn qualified_name(&self, function: &Function) -> String {
        format!("{}.{}", self.name, function.name)
    }

    pub fn tool_names(&self) -> impl Iterator<Item = String> + '_ {
        self.tools.iter().map(|f| self.qualified_name(f))
    }

    pub fn catalog(&self) -> impl Iterator<Item = Value> + '_ {
        self.tools.iter().map(|f| {
            json!({
                "name":self.qualified_name(f),
                "description":f.description
            })
        })
    }
}
