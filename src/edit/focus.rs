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
            let (start, end) = super::line_bounds(lines).ok_or_else(syntax)?;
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

    /// Ordered unique files behind the opening excerpts. Repeated disjoint
    /// ranges share one grant and one whole-file comparison.
    pub fn paths(&self) -> Vec<&str> {
        match self {
            Self::Opening(path) => vec![path],
            Self::Lines(ranges) => {
                let mut paths = Vec::with_capacity(ranges.len());
                for item in ranges {
                    if !paths.contains(&item.path.as_str()) {
                        paths.push(item.path.as_str());
                    }
                }
                paths
            }
        }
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
