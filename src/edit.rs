//! Exact, private batch edits. The only authority is the immutable CLI selection.
//! Every handle belongs to this task, tool instance, revision and byte range.
use crate::{
    problem::{Problem, Result, digest},
    source::{self, FILE_CAP, Files, Original, PATCH_CAP, Scope},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    time::Duration,
};

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Edit {
    pub span: String,
    pub old: String,
    pub new: String,
}

struct Span {
    revision: String,
    path: String,
    start: usize,
    end: usize,
    line: usize,
    last: usize,
    hash: String,
}
pub struct Workspace {
    pub scope: Scope,
    pub original: Original,
    pub files: Files,
    pub revision: String,
    pub generation: usize,
    spans: BTreeMap<String, Span>,
    next_handle: usize,
    seen: BTreeSet<String>,
    pub patch: String,
}
impl Workspace {
    pub fn new(scope: Scope, base: Original) -> Self {
        let revision = scope.revision.clone();
        Self {
            scope,
            files: (*base).clone(),
            original: base,
            seen: BTreeSet::from([revision.clone()]),
            revision,
            generation: 0,
            spans: BTreeMap::new(),
            next_handle: 1,
            patch: String::new(),
        }
    }
    pub fn alias(&self) -> String {
        format!("r{}", self.generation)
    }
    pub fn search(&self, path: &str, query: &str) -> Result<Value> {
        if query.is_empty() || query.contains(['\n', '\r']) || query.len() > 160 {
            return Err(Problem::blocked(
                "Search for one nonempty literal up to 160 bytes.",
            ));
        }
        if !path.is_empty() && !self.files.contains_key(path) {
            return Err(Problem::blocked("Search path is outside the approval."));
        }
        let pattern = aho_corasick::AhoCorasick::new([query])
            .map_err(|_| Problem::blocked("Cannot compile the literal."))?;
        let mut hits = vec![];
        let mut total = 0;
        for (p, text) in &self.files {
            if path.is_empty() || path == p {
                let mut line = 1;
                let mut next = 0;
                for m in pattern.find_iter(text.as_ref()) {
                    if hits.len() < 24 {
                        line += text[next..m.start()]
                            .bytes()
                            .filter(|&b| b == b'\n')
                            .count();
                        next = m.start();
                        let sample: String = text[next..]
                            .split('\n')
                            .next()
                            .unwrap_or_default()
                            .chars()
                            .take(96)
                            .collect();
                        hits.push(json!({"path":p,"line":line,"byte":next,"excerpt":sample}));
                    }
                    total += 1;
                }
            }
        }
        Ok(
            json!({"matches":total,"truncated":total>hits.len(),"hits":hits,"scope":"selected files only","edit":"inspect the exact lines to obtain a span"}),
        )
    }

    pub fn inspect(&mut self, path: &str, start: usize, end: usize, query: &str) -> Result<Value> {
        if !query.is_empty() {
            return self.search(path, query);
        }
        let text = self.files.get(path).ok_or_else(|| {
            Problem::blocked("Specify one approved path or search for a literal.")
        })?;
        let from = start.max(1);
        let to = if end == 0 {
            from.saturating_add(99)
        } else {
            end
        };
        if to < from || to.saturating_sub(from) > 199 {
            return Err(Problem::blocked(
                "Choose an inclusive range of 1–200 lines.",
            ));
        }
        let mut bytes = 0;
        let mut range = None;
        let mut last = 0;
        for (i, line) in text.split_inclusive('\n').enumerate() {
            if i + 1 > to {
                break;
            }
            if i + 1 >= from {
                let begin = *range.get_or_insert(bytes);
                if bytes + line.len() - begin > 12 * 1024 {
                    break;
                }
                last = i + 1;
            }
            bytes += line.len();
        }
        if text.is_empty() && from == 1 {
            range = Some(0);
            last = 1;
        }
        let begin = range.filter(|_| last > 0).ok_or_else(|| {
            Problem::partial("No complete line fit the requested range or 12 KiB span allowance.")
        })?;
        let body = &text[begin..bytes];
        let name = if let Some((id, _)) = self.spans.iter().find(|(_, s)| {
            s.path == path && s.start == begin && s.end == bytes && s.revision == self.revision
        }) {
            id.clone()
        } else {
            let handle = format!("s{}", self.next_handle);
            self.next_handle += 1;
            self.spans.insert(
                handle.clone(),
                Span {
                    revision: self.revision.clone(),
                    path: path.into(),
                    start: begin,
                    end: bytes,
                    line: from,
                    last,
                    hash: digest("bolt.span/1", &[body.as_bytes()]),
                },
            );
            handle
        };
        Ok(
            json!({"path":path,"start":from,"end":last,"more":bytes<text.len(),"span":name,"base":self.alias(),
            "editable":self.scope.entries[path].writable,"new_file":!self.scope.entries[path].manifest.present,"text":body}),
        )
    }

    pub fn reference(&self, id: &str) -> Result<Value> {
        let span = self
            .spans
            .get(id)
            .ok_or_else(|| Problem::blocked("Cite an exact inspected span such as s1."))?;
        if span.revision != self.revision {
            return Err(Problem::stale(
                "Inspect again on the current private revision.",
            ));
        }
        Ok(
            json!({"path":span.path,"line":span.line,"from":span.start,"to":span.end,
            "revision":span.revision,"content":span.hash}),
        )
    }

    /// A retry gets only bounded, explicitly inspected ranges. An old handle
    /// supplies a location for this read. It never authorizes another write.
    pub fn refresh_edited(&mut self, edits: &[Edit]) -> Vec<Value> {
        let mut seen = BTreeSet::new();
        let mut refreshed = Vec::new();
        let mut remaining = 12 * 1024;
        for edit in edits {
            if refreshed.len() == 4 || remaining == 0 {
                break;
            }
            if !seen.insert(&edit.span) {
                continue;
            }
            let Some(old) = self.spans.get(&edit.span) else {
                continue;
            };
            let (path, start, end) = (old.path.clone(), old.line, old.last);
            if !self.scope.entries[&path].writable {
                continue;
            }
            let extra = if old.revision != self.revision {
                edit.new
                    .lines()
                    .count()
                    .saturating_sub(edit.old.lines().count())
            } else {
                0
            };
            let end = (end + extra).min(start + 199);
            if let Ok(value) = self.inspect(&path, start, end, "") {
                let bytes = serde_json::to_vec(&value).unwrap().len();
                if bytes <= remaining {
                    remaining -= bytes;
                    refreshed.push(value);
                }
            }
        }
        refreshed
    }

    pub fn change(&mut self, base: &str, edits: &[Edit]) -> Result<Value> {
        if base != self.alias() && base != self.revision {
            return Err(Problem::stale("Wrong base. Inspect the current revision."));
        }
        if !(1..=16).contains(&edits.len()) {
            return Err(Problem::blocked("Submit 1–16 exact edits at once."));
        }
        let mut by_path: BTreeMap<&str, Vec<(usize, usize, &str)>> = BTreeMap::new();
        for edit in edits {
            let span = self
                .spans
                .get(&edit.span)
                .ok_or_else(|| Problem::stale("Unknown span. Inspect before editing."))?;
            if !self.scope.entries[&span.path].writable {
                return Err(Problem::blocked("This path was approved for reading only."));
            }
            if span.revision != self.revision {
                return Err(Problem::stale(
                    "That span belongs to an old revision. Inspect it again.",
                ));
            }
            let body = &self.files[&span.path][span.start..span.end];
            if digest("bolt.span/1", &[body.as_bytes()]) != span.hash {
                return Err(Problem::recovery("Span identity changed."));
            }
            if edit.old == edit.new || (edit.old.is_empty() && !body.is_empty()) {
                return Err(Problem::partial(
                    "Supply a changed, nonempty exact preimage within the span.",
                ));
            }
            let at = body.find(&edit.old).ok_or_else(|| {
                Problem::partial("The old text differs. Copy exact bytes from the current span.")
            })?;
            if !edit.old.is_empty()
                && body[at + edit.old.chars().next().unwrap().len_utf8()..].contains(&edit.old)
            {
                return Err(Problem::partial(
                    "Ambiguous preimage. Include more context or inspect a smaller range.",
                ));
            }
            source::safe_text(&edit.new)?;
            let offset = span.start + at;
            by_path.entry(&span.path).or_default().push((
                offset,
                offset + edit.old.len(),
                &edit.new,
            ));
        }
        let mut files = self.files.clone();
        for (path, changes) in &mut by_path {
            changes.sort_by_key(|e| e.0);
            if changes
                .windows(2)
                .any(|w| w[0].1 > w[1].0 || w[0].0 == w[1].0)
            {
                return Err(Problem::partial("Overlapping edits. No changes installed."));
            }
            let text = files.get_mut(*path).unwrap();
            let crlf = text.contains("\r\n") && !bare_lf(text);
            // Validate the same per-edit bound as a back-to-front application,
            // then assemble the final file in a single forward pass.
            let mut length = text.len();
            for &(start, end, next) in changes.iter().rev() {
                length = length - (end - start) + next.len();
                if length > FILE_CAP {
                    return Err(Problem::exhausted("Edited file would exceed 128 KiB."));
                }
            }
            let mut changed = String::with_capacity(length);
            let mut from = 0;
            for &(start, end, next) in changes.iter() {
                changed.push_str(&text[from..start]);
                changed.push_str(next);
                from = end;
            }
            changed.push_str(&text[from..]);
            if crlf && bare_lf(&changed) {
                return Err(Problem::partial(
                    "The source uses CRLF. Preserve the exact line endings.",
                ));
            }
            *text = changed.into();
        }
        let paths = by_path.keys().map(|s| (*s).to_owned()).collect::<Vec<_>>();
        self.install(files)?;
        Ok(
            json!({"base":self.alias(),"revision":self.revision,"changed":paths,"patch_bytes":self.patch.len(),
            "note":"Whole batch installed privately. Use fresh handles for the current revision."}),
        )
    }

    pub fn import(&mut self, patch: &str) -> Result<()> {
        let files = apply(&self.scope, &self.original, patch)?;
        self.install(files)
    }
    fn install(&mut self, files: Files) -> Result<()> {
        let revision = self.scope.private_id(&files, &self.original)?;
        if self.seen.contains(&revision) {
            return Err(Problem::partial(
                "Already tried that revision. No change or check was made.",
            ));
        }
        let patch = diff(&self.scope, &self.original, &files)?;
        if apply(&self.scope, &self.original, &patch)? != files {
            return Err(Problem::recovery(
                "The patch did not reproduce the exact private revision.",
            ));
        }
        self.scope.guard(&self.original)?;
        self.seen.insert(revision.clone());
        self.files = files;
        self.revision = revision;
        self.generation += 1;
        self.patch = patch;
        // Retain only immutable descriptors, bounded by the task decision limit.
        // Both change and reference check the full revision before resolving bytes.
        Ok(())
    }
}

fn bare_lf(text: &str) -> bool {
    text.as_bytes()
        .iter()
        .enumerate()
        .any(|(i, &byte)| byte == b'\n' && (i == 0 || text.as_bytes()[i - 1] != b'\r'))
}

fn diff(scope: &Scope, base: &Files, files: &Files) -> Result<String> {
    let mut out = String::new();
    for (path, old) in base {
        let new = &files[path];
        if new == old {
            continue;
        }
        let from = if scope.entries[path].manifest.present {
            format!("a/{path}")
        } else {
            "/dev/null".to_owned()
        };
        let patch = similar::TextDiff::configure()
            .timeout(Duration::from_millis(120))
            .diff_lines(old.as_ref(), new.as_ref())
            .unified_diff()
            .context_radius(3)
            .header(&from, &format!("b/{path}"))
            .to_string();
        if out.len() + patch.len() > PATCH_CAP {
            return Err(Problem::exhausted("Unified patch exceeds 160 KiB."));
        }
        out.push_str(&patch);
    }
    Ok(out)
}

fn offset(token: &str, sign: char) -> Option<(usize, usize)> {
    let field = token.strip_prefix(sign)?;
    let (start, count) = field.split_once(',').unwrap_or((field, "1"));
    if !start
        .bytes()
        .chain(count.bytes())
        .all(|b| b.is_ascii_digit())
    {
        return None;
    }
    let n: usize = start.parse().ok()?;
    let len: usize = count.parse().ok()?;
    if n > FILE_CAP + 1 || len > FILE_CAP + 1 {
        return None;
    }
    Some((if len == 0 { n } else { n.checked_sub(1)? }, len))
}

fn header(s: &str) -> Option<(usize, usize, usize, usize)> {
    let mut fields = s.trim_end().split(' ');
    if fields.next()? != "@@" {
        return None;
    }
    let (at, del) = offset(fields.next()?, '-')?;
    let (dst, add) = offset(fields.next()?, '+')?;
    if fields.next()? != "@@" {
        return None;
    }
    Some((at, del, dst, add))
}

/// Reconstruct exact bytes. Callers must validate the entire revision via
/// Scope before installation or compare with an already validated candidate.
pub fn apply(scope: &Scope, base: &Files, patch: &str) -> Result<Files> {
    let unsupported = || {
        Problem::blocked(
            "Use exact unified hunks on selected editable files. No extra paths, file operations, mode changes or binary patches.",
        )
    };
    let conflict =
        || Problem::stale("A patch preimage or line offset differs from the sealed source.");
    if patch.len() > PATCH_CAP || !patch.ends_with('\n') {
        return Err(unsupported());
    }
    let mut lines = patch.split_inclusive('\n').peekable();
    let mut seen = BTreeSet::new();
    let mut result = base.clone();
    while lines.peek().is_some() {
        let git = lines.next_if(|s| s.starts_with("diff --git "));
        let creating = git.is_some() && lines.next_if_eq(&"new file mode 100644\n").is_some();
        let index = if git.is_some() {
            lines.next_if(|s| s.starts_with("index "))
        } else {
            None
        };
        let from = lines.next().ok_or_else(unsupported)?;
        let old = lines
            .next()
            .and_then(|s| s.strip_prefix("+++ b/"))
            .and_then(|s| s.strip_suffix('\n'))
            .ok_or_else(unsupported)?;
        let entry = scope.entries.get(old).ok_or_else(unsupported)?;
        let absent = !entry.manifest.present;
        if !seen.insert(old)
            || !entry.writable
            || (absent && from != "--- /dev/null\n")
            || (!absent && from != format!("--- a/{old}\n"))
            || (git.is_some() && creating != absent)
            || git.is_some_and(|v| v != format!("diff --git a/{old} b/{old}\n"))
        {
            return Err(unsupported());
        }
        if let Some(index) = index {
            let mut f = index.trim_end().split(' ').skip(1);
            let (x, y) = f
                .next()
                .and_then(|s| s.split_once(".."))
                .ok_or_else(unsupported)?;
            if creating && !x.bytes().all(|b| b == b'0')
                || [x, y].iter().any(|s| {
                    !(4..=64).contains(&s.len()) || !s.bytes().all(|b| b.is_ascii_hexdigit())
                })
                || f.next().is_some_and(|v| {
                    v != if scope.entries[old].manifest.mode & 0o111 != 0 {
                        "100755"
                    } else {
                        "100644"
                    }
                })
                || f.next().is_some()
            {
                return Err(unsupported());
            }
        }
        let text = base.get(old).ok_or_else(unsupported)?;
        // A 128 KiB newline-only source would need a 2 MiB slice table.
        // Hunks are monotonically ordered, so one cursor is enough.
        let mut src = text.split_inclusive('\n');
        let line_count = src.clone().count();
        let mut next = String::with_capacity(text.len());
        let (mut taken, mut written) = (0, 0);
        while let Some(h) = lines.next_if(|s| s.starts_with("@@ ")) {
            let (at, del, dst, add) = header(h).ok_or_else(unsupported)?;
            if at < taken || at + del > line_count || written + at - taken != dst || del + add == 0
            {
                return Err(conflict());
            }
            for l in src.by_ref().take(at - taken) {
                next.push_str(l);
            }
            taken = at;
            written = dst;
            while taken < at + del || written < dst + add {
                let line = lines.next().ok_or_else(unsupported)?;
                let kind = line.as_bytes()[0];
                if !matches!(kind, b' ' | b'+' | b'-') {
                    return Err(unsupported());
                }
                let mut v = &line[1..];
                if lines
                    .next_if_eq(&"\\ No newline at end of file\n")
                    .is_some()
                {
                    v = v.strip_suffix('\n').ok_or_else(unsupported)?;
                    if (kind != b'+' && taken + 1 != line_count)
                        || (kind != b'-' && written + 1 != dst + add)
                    {
                        return Err(unsupported());
                    }
                }
                if kind != b'+' {
                    if taken >= at + del || src.next() != Some(v) {
                        return Err(conflict());
                    }
                    taken += 1;
                }
                if kind != b'-' {
                    if written >= dst + add || next.len() + v.len() > FILE_CAP {
                        return Err(unsupported());
                    }
                    next.push_str(v);
                    written += 1;
                }
            }
        }
        for l in src {
            next.push_str(l);
        }
        if next == text.as_ref() {
            return Err(unsupported());
        }
        result.insert(old.into(), next.into());
    }
    if seen.is_empty() {
        return Err(unsupported());
    }
    Ok(result)
}
