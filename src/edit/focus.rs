//! A user-selected starting view cannot add a file or change its authority.
use super::{LineRange, Problem, Result, Scope, Value, Workspace, json, source};

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Extent {
    Opening,
    Exact,
}

pub(crate) struct Focus {
    ranges: Vec<LineRange>,
    extent: Extent,
}

fn syntax() -> Problem {
    Problem::blocked(
        "Use 1–8 comma-separated approved paths, or give an exact line or range for every path.",
    )
}

impl Focus {
    pub fn parse(raw: &str) -> Result<Self> {
        if raw.len() > 4096 {
            return Err(syntax());
        }
        let extent = if raw.contains(':') {
            Extent::Exact
        } else {
            Extent::Opening
        };
        let mut ranges = Vec::new();
        for part in raw.split(',') {
            if ranges.len() == 8 {
                return Err(syntax());
            }
            let (path, start, end) = match extent {
                Extent::Opening => (part, 1, 100),
                Extent::Exact => {
                    let (path, lines) = part.split_once(':').ok_or_else(syntax)?;
                    let (start, end) = super::line_bounds(lines).ok_or_else(syntax)?;
                    (path, start, end)
                }
            };
            source::valid_path(path)?;
            source::safe_text(path)?;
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
        // Repeating a plain path would request the same opening twice.
        super::validate_ranges(&ranges)?;
        Ok(Self { ranges, extent })
    }

    /// Repeated disjoint ranges share one grant and one whole-file comparison.
    pub fn paths(&self) -> Vec<&str> {
        let mut paths = Vec::with_capacity(self.ranges.len());
        for item in &self.ranges {
            if !paths.contains(&item.path.as_str()) {
                paths.push(item.path.as_str());
            }
        }
        paths
    }

    pub fn approved(&self, scope: &Scope) -> bool {
        self.ranges
            .iter()
            .all(|r| scope.entries.contains_key(&r.path))
    }

    pub fn plan(&self) -> Value {
        match (self.extent, self.ranges.as_slice()) {
            (Extent::Opening, [one]) => {
                json!({"path":one.path,"start":1,"lines":100,"max_bytes":12*1024})
            }
            (Extent::Opening, _) => {
                json!({"paths":self.paths(),"start":1,"lines":100,"max_bytes":12*1024})
            }
            (Extent::Exact, _) => json!({"ranges":self.ranges,"max_bytes":12*1024}),
        }
    }

    /// Reject a request which cannot fit before booting a VM. When a task
    /// restores a revision, only the restored bytes can decide the bounds.
    pub fn preflight(&self, workspace: &Workspace) -> Result<()> {
        workspace.range_bounds(&self.ranges, self.extent).map(drop)
    }

    pub fn inspect(&self, workspace: &mut Workspace) -> Result<Value> {
        workspace.range_views(&self.ranges, self.extent)
    }
}
