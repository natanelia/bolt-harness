//! A user-selected starting view. New focus syntax can narrow the opening
//! read to exact lines, but can never add a file or change its authority.
use super::{LineRange, Problem, Result, Scope, Value, Workspace, json, source};

pub(crate) enum Focus {
    Opening(String),
    Lines(Vec<LineRange>),
}

fn syntax() -> Problem {
    Problem::blocked(
        "Focus needs one approved path or up to eight comma-separated PATH:LINE or PATH:START-END ranges.",
    )
}

fn line(raw: &str) -> Result<usize> {
    if raw.is_empty() || raw.starts_with('0') || !raw.bytes().all(|b| b.is_ascii_digit()) {
        return Err(syntax());
    }
    raw.parse().map_err(|_| syntax())
}

impl Focus {
    pub fn parse(raw: &str) -> Result<Self> {
        if raw.len() > 4096 {
            return Err(syntax());
        }
        if !raw.contains([':', ',']) {
            source::valid_path(raw)?;
            source::safe_text(raw)?;
            return Ok(Self::Opening(raw.to_owned()));
        }
        let mut ranges = Vec::new();
        for part in raw.split(',') {
            if ranges.len() == 8 {
                return Err(syntax());
            }
            let (path, lines) = part.split_once(':').ok_or_else(syntax)?;
            source::valid_path(path)?;
            source::safe_text(path)?;
            let (start, end) = match lines.split_once('-') {
                Some((a, b)) => (line(a)?, line(b)?),
                None => {
                    let n = line(lines)?;
                    (n, n)
                }
            };
            if end < start || end - start >= 200 {
                return Err(Problem::blocked(
                    "Choose an inclusive range of 1–200 lines.",
                ));
            }
            ranges.push(LineRange {
                path: path.to_owned(),
                start,
                end,
            });
        }
        super::validate_ranges(&ranges)?;
        Ok(Self::Lines(ranges))
    }

    pub fn approved(&self, scope: &Scope) -> bool {
        match self {
            Self::Opening(path) => scope.entries.contains_key(path),
            Self::Lines(ranges) => ranges.iter().all(|r| scope.entries.contains_key(&r.path)),
        }
    }

    pub fn plan(&self) -> Value {
        match self {
            Self::Opening(path) => json!({"path":path,"start":1,"lines":100,"max_bytes":12*1024}),
            Self::Lines(ranges) => json!({"ranges":ranges,"max_bytes":12*1024}),
        }
    }

    /// Reject a request which cannot fit before booting a VM. When a task
    /// restores a revision, only the restored bytes can decide the bounds.
    pub fn preflight(&self, workspace: &Workspace) -> Result<()> {
        match self {
            Self::Opening(path) => workspace.bounds(path, 1, 0, false).map(drop),
            Self::Lines(ranges) => workspace.range_bounds(ranges).map(drop),
        }
    }

    pub fn inspect(&self, workspace: &mut Workspace) -> Result<Value> {
        match self {
            Self::Opening(path) => workspace.inspect(path, 1, 0, ""),
            Self::Lines(ranges) => workspace.exact_ranges(ranges),
        }
    }
}
