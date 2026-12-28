//! Exact, private batch edits. The only authority is the immutable CLI selection.
//! Every handle belongs to this task, tool instance, revision and byte range.
mod focus;
mod line;
#[cfg(test)]
mod tests;
use crate::{
    problem::{Problem, Result, digest},
    source::{self, FILE_CAP, Files, Original, PATCH_CAP, Scope},
};
use focus::Extent;
pub(crate) use focus::Focus;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
    time::Duration,
};

#[derive(Debug, Serialize, Deserialize)]
#[serde(untagged, deny_unknown_fields)]
pub enum Edit {
    Exact {
        span: String,
        old: String,
        new: String,
    },
    Replace {
        span: String,
        replace: String,
    },
    Delete {
        span: String,
        delete: bool,
    },
}

impl Edit {
    pub fn parts(&self) -> (&str, Option<&str>, &str) {
        match self {
            Self::Exact { span, old, new } => (span, Some(old), new),
            Self::Replace { span, replace } => (span, None, replace),
            Self::Delete { span, .. } => (span, None, ""),
        }
    }
}

/// Inclusive, explicit line bounds for a single member of an inspection.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct LineRange {
    pub path: String,
    pub start: usize,
    pub end: usize,
}

/// Shared syntax for exact line selectors in focus, chat and local reads.
pub(crate) fn line_bounds(selector: &str) -> Option<(usize, usize)> {
    fn number(raw: &str) -> Option<usize> {
        if raw.is_empty() || raw.starts_with('0') || !raw.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        raw.parse().ok()
    }
    let (a, b) = selector.split_once('-').unwrap_or((selector, selector));
    Some((number(a)?, number(b)?))
}

pub(crate) fn validate_ranges(ranges: &[LineRange]) -> Result<()> {
    for (i, item) in ranges.iter().enumerate() {
        if item.start == 0
            || item.end == 0
            || ranges[..i]
                .iter()
                .any(|p| p.path == item.path && p.start <= item.end && p.end >= item.start)
        {
            return Err(Problem::blocked(
                "Use disjoint 1-based inclusive line ranges.",
            ));
        }
    }
    Ok(())
}

struct Bounds {
    begin: usize,
    end: usize,
    first: usize,
    last: usize,
}

pub enum Recalled {
    Window(Value),
    File(ReadFile),
}

#[derive(Clone)]
struct Span {
    revision: String,
    path: String,
    start: usize,
    end: usize,
    line: usize,
    last: usize,
    hash: String,
    from_group: bool,
}
/// An ordered, validated selection from a single private revision. The
/// controller retains references to the already approved immutable bytes.
pub struct ReadGroup {
    pub files: Vec<ReadFile>,
    pub bytes: usize,
    pub fresh: bool,
}
pub struct ReadFile {
    pub path: String,
    pub span: String,
    pub text: Arc<str>,
}
#[derive(Clone)]
pub struct Workspace {
    pub scope: Arc<Scope>,
    pub original: Original,
    pub files: Files,
    pub revision: String,
    pub generation: usize,
    spans: BTreeMap<String, Span>,
    next_handle: usize,
    seen: BTreeSet<String>,
    pub patch: String,
}
pub fn validate_literal(query: &str) -> Result<()> {
    if query.is_empty() || query.contains(['\n', '\r']) || query.len() > 160 {
        return Err(Problem::blocked(
            "Search for one nonempty literal up to 160 bytes.",
        ));
    }
    Ok(())
}

/// Validate the entire group before issuing a citation for any member.
pub fn validate_literals(queries: &[String]) -> Result<()> {
    if !(1..=4).contains(&queries.len()) {
        return Err(Problem::blocked("Choose 1–4 independent literal searches."));
    }
    for (i, query) in queries.iter().enumerate() {
        validate_literal(query)?;
        source::safe_text(query)?;
        if queries[..i].contains(query) {
            return Err(Problem::blocked("Use distinct literals in a search group."));
        }
    }
    Ok(())
}

impl Workspace {
    pub fn new(scope: Arc<Scope>, base: Original) -> Self {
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
    /// After a private cross-folder batch all outstanding handles expire,
    /// including handles from unchanged files and earlier observations.
    pub(crate) fn discard_spans(&mut self) {
        self.spans.clear();
    }

    pub(crate) fn has_spans(&self) -> bool {
        !self.spans.is_empty()
    }
    /// A hint may name only a current, unambiguous handle. The normal parser
    /// and workspace still check the handle before any action.
    pub(crate) fn only_span(&self) -> Option<(&str, bool)> {
        let mut iter = self
            .spans
            .iter()
            .filter(|(_, s)| s.revision == self.revision);
        let (id, s) = iter.next()?;
        if iter.next().is_some() {
            return None;
        }
        Some((id, self.scope.entries.get(&s.path)?.editable()))
    }
    pub(crate) fn single_line(&self, id: &str) -> bool {
        self.spans.get(id).is_some_and(|s| {
            s.revision == self.revision && s.line == s.last && s.end - s.start <= 1024
        })
    }
    pub fn alias(&self) -> String {
        format!("r{}", self.generation)
    }
    pub fn search(&mut self, path: &str, query: &str, include_line: bool) -> Result<Value> {
        self.search_limited(path, query, include_line, 24)
    }
    pub fn preview_search(&mut self, query: &str, grouped: bool) -> Result<Value> {
        self.search_limited("", query, false, if grouped { 8 } else { 24 })
    }
    fn search_limited(
        &mut self,
        path: &str,
        query: &str,
        include_line: bool,
        limit: usize,
    ) -> Result<Value> {
        validate_literal(query)?;
        if !path.is_empty() && !self.files.contains_key(path) {
            return Err(Problem::blocked("Search path is outside the approval."));
        }
        // The request carries one literal. Compile its finder once and reuse
        // it across the approved files. UTF-8 literals start on code points.
        let pattern = memchr::memmem::Finder::new(query.as_bytes());
        let mut hits = vec![];
        let mut total = 0;
        let mut candidate = None;
        for (p, text) in &self.files {
            if path.is_empty() || path == p {
                let mut line = 1;
                let mut next = 0;
                for start in pattern.find_iter(text.as_bytes()) {
                    if hits.len() < limit {
                        line += memchr::memchr_iter(b'\n', &text.as_bytes()[next..start]).count();
                        next = start;
                        if include_line && total == 0 {
                            candidate = Some((p.clone(), line, next));
                        }
                        let sample: String = text[next..]
                            .chars()
                            .take(96)
                            .take_while(|&ch| ch != '\n')
                            .collect();
                        hits.push(json!({"path":p,"line":line,"byte":next,"excerpt":sample}));
                    }
                    total += 1;
                }
            }
        }
        let mut answer = json!({"matches":total,"truncated":total>hits.len(),"hits":hits,"scope":"selected files only","edit":"inspect the exact lines to obtain a span"});
        if total == 1
            && let Some((path, line, start)) = candidate
        {
            // Defer extracting a line until we know there is just one hit.
            // Non-overlapping counts alone miss "aba" twice in "ababa".
            let text = &self.files[&path];
            let from = text[..start].rfind('\n').map_or(0, |i| i + 1);
            let to = text[start..]
                .find('\n')
                .map_or(text.len(), |i| start + i + 1);
            if to - from <= 1024 && text[from..to].rfind(query) == Some(start - from) {
                // The match already supplies both byte bounds and the line.
                // Use the same handle path as a range read without rescanning.
                answer["citation"] = self.span_view(&path, from, to, line, line);
                answer["edit"] = if self.scope.entries[&path].removable() {
                    json!("private removal only, using a complete deletable span")
                } else if self.scope.entries[&path].writable {
                    json!("use citation.span for this exact line")
                } else {
                    json!("read only")
                };
            }
        }
        Ok(answer)
    }

    pub fn inspect(&mut self, path: &str, start: usize, end: usize, query: &str) -> Result<Value> {
        self.inspect_window(path, start, end, query, false)
    }

    pub fn inspect_window(
        &mut self,
        path: &str,
        start: usize,
        end: usize,
        query: &str,
        attached_read: bool,
    ) -> Result<Value> {
        if !query.is_empty() {
            return self.search(path, query, false);
        }
        let b = self.bounds(path, start, end, attached_read)?;
        Ok(self.span_view(path, b.begin, b.end, b.first, b.last))
    }

    /// Validate the entire batch, including its aggregate byte cost, before
    /// issuing any handles. There is no partial prefix or implicit paging.
    pub fn inspect_ranges(&mut self, ranges: &[LineRange]) -> Result<Value> {
        if !(2..=8).contains(&ranges.len()) {
            return Err(Problem::blocked("Select 2–8 explicit line ranges."));
        }
        validate_ranges(ranges)?;
        self.range_views(ranges, Extent::Exact)
    }

    fn range_bounds(&self, ranges: &[LineRange], extent: Extent) -> Result<Vec<Bounds>> {
        let mut bounds = Vec::with_capacity(ranges.len());
        let mut bytes = 0;
        for LineRange { path, start, end } in ranges {
            let b = self.bounds(path, *start, *end, false)?;
            bytes += b.end - b.begin;
            // A short file is a complete opening. A multi-file opening
            // must never silently lose lines to an individual byte cap.
            // Keep the existing single-path preview and strict exact ranges.
            let complete = b.last == *end
                || extent == Extent::Opening
                    && (ranges.len() == 1 || b.end == self.files[path].len());
            if !complete || bytes > 12 * 1024 {
                return Err(Problem::partial(match extent {
                    Extent::Opening => {
                        "The first 100 lines of each file must fit within 12 KiB total. Select fewer files or exact ranges."
                    }
                    Extent::Exact => {
                        "Each range must fit exactly. Choose existing lines within 12 KiB total."
                    }
                }));
            }
            bounds.push(b);
        }
        Ok(bounds)
    }

    fn range_views(&mut self, ranges: &[LineRange], extent: Extent) -> Result<Value> {
        let bounds = self.range_bounds(ranges, extent)?;
        if let ([item], [b]) = (ranges, bounds.as_slice()) {
            return Ok(self.span_view(&item.path, b.begin, b.end, b.first, b.last));
        }
        let spans = ranges
            .iter()
            .zip(bounds)
            .map(|(item, b)| self.span_view(&item.path, b.begin, b.end, b.first, b.last))
            .collect::<Vec<_>>();
        let mut value = json!({});
        value["ranges"] = Value::Array(spans);
        Ok(value)
    }

    fn bounds(&self, path: &str, start: usize, end: usize, attached_read: bool) -> Result<Bounds> {
        let text = self.files.get(path).ok_or_else(|| {
            Problem::blocked("Specify one approved path or search for a literal.")
        })?;
        let from = start.max(1);
        let to = if end == 0 {
            from.saturating_add(99)
        } else {
            end
        };
        // Only a deliberately larger read in an attached investigation opts in.
        // Keep ordinary snippets, edits, model prompts and refreshes at 12 KiB.
        // Approved control characters need at most 2x expansion in JSON and
        // 4x when quoted again by MCP, below the 95/150 KiB frame limits.
        let wide = attached_read && !self.scope.entries[path].writable;
        let max_lines = if wide { 512 } else { 200 };
        if to < from || to - from >= max_lines {
            return Err(Problem::blocked(format!(
                "Choose an inclusive range of 1–{max_lines} lines."
            )));
        }
        let kib = if wide && to - from >= 200 { 32 } else { 12 };
        let missing = || {
            Problem::partial(format!(
                "No complete line fit the requested range or {kib} KiB span allowance."
            ))
        };
        let begin = line::after_breaks(text, from - 1).ok_or_else(missing)?;
        let mut bytes = begin;
        let mut last = 0;
        for (i, body) in text[begin..]
            .split_inclusive('\n')
            .take(to - from + 1)
            .enumerate()
        {
            if bytes + body.len() - begin > kib * 1024 {
                break;
            }
            bytes += body.len();
            last = from + i;
        }
        if text.is_empty() && from == 1 {
            last = 1;
        } else if last == 0 {
            return Err(missing());
        }
        Ok(Bounds {
            begin,
            end: bytes,
            first: from,
            last,
        })
    }

    fn span_view(
        &mut self,
        path: &str,
        begin: usize,
        end: usize,
        first: usize,
        last: usize,
    ) -> Value {
        let name = self.handle(path, begin, end, first, last, false);
        self.describe_span(&name, &self.spans[&name])
    }

    fn describe_span(&self, id: &str, span: &Span) -> Value {
        let source = &self.files[&span.path];
        let entry = &self.scope.entries[&span.path];
        let mut view = json!({"path":span.path,"start":span.line,"end":span.last,
            "more":span.end<source.len(),"span":id,"base":self.alias(),"editable":entry.editable(),
            "new_file":!entry.manifest.present && source.is_empty(),"text":&source[span.start..span.end]});
        if entry.removable() {
            view["deletable"] =
                json!(span.start == 0 && span.end == source.len() && !source.is_empty());
            view["deleted"] = json!(source.is_empty());
        }
        view
    }

    fn handle(
        &mut self,
        path: &str,
        begin: usize,
        bytes: usize,
        from: usize,
        last: usize,
        from_group: bool,
    ) -> String {
        if let Some((id, _)) = self.spans.iter().find(|(_, s)| {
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
                    from_group,
                    hash: digest("bolt.span/1", &[&self.files[path].as_bytes()[begin..bytes]]),
                },
            );
            handle
        }
    }

    pub fn read_group(
        &mut self,
        paths: Vec<String>,
        mut admit: impl FnMut(&str) -> Result<()>,
    ) -> Result<ReadGroup> {
        let mut seen = BTreeSet::new();
        let mut bytes = 0;
        // Validate every precondition before allocating a single handle. A
        // denied or oversized last file must not reveal an authorized prefix.
        for path in &paths {
            let Some(entry) = self.scope.entries.get(path) else {
                return Err(Problem::blocked("Read outside the approved selection."));
            };
            if !seen.insert(path) || entry.writable || !entry.manifest.present {
                return Err(Problem::blocked("Use distinct, existing read-only files."));
            }
            bytes += self.files[path].len();
        }
        if bytes > FILE_CAP {
            return Err(Problem::partial(
                "Selected files exceed 128 KiB in total. Request fewer files or a line range.",
            ));
        }
        for path in &paths {
            admit(&self.files[path])?;
        }
        let initial = self.next_handle;
        let mut files = Vec::with_capacity(paths.len());
        for path in paths {
            let text = Arc::clone(&self.files[&path]);
            let last = memchr::memchr_iter(b'\n', text.as_bytes()).count()
                + usize::from(!text.ends_with('\n'));
            let span = self.handle(&path, 0, text.len(), 1, last, true);
            files.push(ReadFile { path, span, text });
        }
        Ok(ReadGroup {
            files,
            bytes,
            fresh: initial != self.next_handle,
        })
    }

    fn current_span(&self, id: &str) -> Result<&Span> {
        let span = self
            .spans
            .get(id)
            .ok_or_else(|| Problem::blocked("Cite an exact inspected span such as s1."))?;
        if span.revision != self.revision {
            return Err(Problem::stale(
                "Inspect again on the current private revision.",
            ));
        }
        Ok(span)
    }

    pub fn reference(&self, id: &str) -> Result<Value> {
        let span = self.current_span(id)?;
        let entry = &self.scope.entries[&span.path];
        let text = &self.files[&span.path];
        if entry.removable() && text.is_empty() {
            return Ok(
                json!({"path":span.path,"revision":span.revision,"absent":true,"content":entry.image(text).revision}),
            );
        }
        Ok(
            json!({"path":span.path,"line":span.line,"from":span.start,"to":span.end,
            "revision":span.revision,"content":span.hash}),
        )
    }

    /// Resolve the original byte interval, never its former line numbers.
    /// The caller rechecks the selection, policy and transport budget.
    pub fn recall(&self, id: &str) -> Result<Recalled> {
        let span = self.current_span(id)?;
        let source = &self.files[&span.path];
        let body = source
            .get(span.start..span.end)
            .ok_or_else(|| Problem::recovery("Span bounds changed."))?;
        if digest("bolt.span/1", &[body.as_bytes()]) != span.hash {
            return Err(Problem::recovery("Span identity changed."));
        }
        let entry = &self.scope.entries[&span.path];
        if span.from_group {
            if span.start != 0
                || span.end != source.len()
                || entry.writable
                || !entry.manifest.present
            {
                return Err(Problem::recovery("Whole-file read identity changed."));
            }
            return Ok(Recalled::File(ReadFile {
                path: span.path.clone(),
                span: id.to_owned(),
                text: Arc::clone(source),
            }));
        }
        Ok(Recalled::Window(self.describe_span(id, span)))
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
            let (id, preimage, replacement) = edit.parts();
            if !seen.insert(id) {
                continue;
            }
            let Some(old) = self.spans.get(id) else {
                continue;
            };
            let (path, start, end) = (old.path.clone(), old.line, old.last);
            if !self.scope.entries[&path].writable {
                continue;
            }
            let extra = if old.revision != self.revision {
                let lines = preimage.map_or(old.last - old.line + 1, |text| text.lines().count());
                replacement.lines().count().saturating_sub(lines)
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
            let (id, preimage, replacement) = edit.parts();
            let span = self
                .spans
                .get(id)
                .ok_or_else(|| Problem::stale("Unknown span. Inspect before editing."))?;
            let entry = &self.scope.entries[&span.path];
            if !entry.writable {
                return Err(Problem::blocked("This path was approved for reading only."));
            }
            match edit {
                Edit::Delete { delete: true, .. } if entry.removable() => (),
                Edit::Delete { .. } => {
                    return Err(Problem::blocked(
                        "Deletion needs --delete on this exact path and delete=true.",
                    ));
                }
                _ if entry.removable() => {
                    return Err(Problem::blocked(
                        "A removal grant does not allow text edits.",
                    ));
                }
                _ => (),
            }
            if span.revision != self.revision {
                return Err(Problem::stale(
                    "That span belongs to an old revision. Inspect it again.",
                ));
            }
            if entry.removable()
                && (span.start != 0 || span.end != self.files[&span.path].len() || span.end == 0)
            {
                return Err(Problem::partial(
                    "Inspect the complete existing file before proposing deletion.",
                ));
            }
            let body = &self.files[&span.path][span.start..span.end];
            if digest("bolt.span/1", &[body.as_bytes()]) != span.hash {
                return Err(Problem::recovery("Span identity changed."));
            }
            let old = preimage.unwrap_or(body);
            if old == replacement || (old.is_empty() && !body.is_empty()) {
                return Err(Problem::partial(
                    "Supply a changed, nonempty exact preimage within the span.",
                ));
            }
            let at = if preimage.is_some() {
                body.find(old).ok_or_else(|| {
                    Problem::partial(
                        "The old text differs. Copy exact bytes from the current span.",
                    )
                })?
            } else {
                0
            };
            if old.len() < body.len()
                && !old.is_empty()
                && body[at + old.chars().next().unwrap().len_utf8()..].contains(old)
            {
                return Err(Problem::partial(
                    "Ambiguous preimage. Include more context or inspect a smaller range.",
                ));
            }
            source::safe_text(replacement)?;
            let offset = span.start + at;
            by_path
                .entry(&span.path)
                .or_default()
                .push((offset, offset + old.len(), replacement));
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

pub fn cites_change(refs: &[Value], base: &Files, candidate: &Files) -> bool {
    refs.iter().any(|r| {
        r["path"]
            .as_str()
            .is_some_and(|path| candidate.get(path) != base.get(path))
    })
}

/// Reconstruct every citation from the delivered bytes, even on recovery.
pub fn valid_refs(scope: &Scope, refs: &[Value], revision: &str, files: &Files) -> bool {
    refs.iter().all(|reference| {
        let check = || {
            let path = reference["path"].as_str()?;
            let text = files.get(path)?;
            let entry = scope.entries.get(path)?;
            if entry.removable() && text.is_empty() {
                return Some(reference==&json!({"path":path,"revision":revision,"absent":true,"content":entry.image(text).revision}));
            }
            if reference.get("absent").is_some() {return Some(false);}
            let start = usize::try_from(reference["from"].as_u64()?).ok()?;
            let end = usize::try_from(reference["to"].as_u64()?).ok()?;
            let body = text.get(start..end)?;
            let line = 1 + memchr::memchr_iter(b'\n', text.get(..start)?.as_bytes()).count();
            Some(
                reference["revision"] == revision
                    && reference["line"] == line
                    && reference["content"] == digest("bolt.span/1", &[body.as_bytes()]),
            )
        };
        check() == Some(true)
    })
}

fn bare_lf(text: &str) -> bool {
    text.as_bytes()
        .iter()
        .enumerate()
        .any(|(i, &byte)| byte == b'\n' && (i == 0 || text.as_bytes()[i - 1] != b'\r'))
}

pub(crate) fn diff(scope: &Scope, base: &Files, files: &Files) -> Result<String> {
    render(scope, base, files, false)
}

/// Generate an inert, canonical inverse and require an exact byte round trip.
/// A creation and deletion must invert each other on the exact same path.
pub(crate) fn inverse(scope: &Scope, base: &Files, files: &Files) -> Result<String> {
    let patch = render(scope, files, base, true)?;
    if &parse(scope, files, &patch, Direction::GeneratedUndo)? != base {
        return Err(Problem::recovery(
            "The inverse did not restore the exact original revision.",
        ));
    }
    Ok(patch)
}

/// Only an explicit create or delete grant can move between membership
/// states. A regular edit to zero bytes has two ordinary path headers.
fn file_sides(entry: &source::Entry, inverse: bool) -> (bool, bool) {
    let pair = (entry.manifest.present, !entry.removable());
    if inverse { (pair.1, pair.0) } else { pair }
}

fn render(scope: &Scope, base: &Files, files: &Files, inverse: bool) -> Result<String> {
    let mut out = String::new();
    for (path, old) in base {
        let new = &files[path];
        if new == old {
            continue;
        }
        let entry = &scope.entries[path];
        let (source, target) = file_sides(entry, inverse);
        if (entry.present(old), entry.present(new)) != (source, target) {
            return Err(Problem::recovery(
                "Inconsistent file operation in the private patch.",
            ));
        }
        let from = if source {
            format!("a/{path}")
        } else {
            "/dev/null".to_owned()
        };
        let to = if target {
            format!("b/{path}")
        } else {
            "/dev/null".to_owned()
        };
        render_file(&mut out, &from, &to, old, new)
            .map_err(|_| Problem::exhausted("Unified patch exceeds 160 KiB."))?;
    }
    Ok(out)
}

/// Enforce the limit while writing, including all previous files and headers.
struct PatchWriter<'a>(&'a mut String);

impl std::fmt::Write for PatchWriter<'_> {
    fn write_str(&mut self, s: &str) -> std::fmt::Result {
        if s.len() > PATCH_CAP.saturating_sub(self.0.len()) {
            return Err(std::fmt::Error);
        }
        self.0.push_str(s);
        Ok(())
    }
}

fn render_file(out: &mut String, from: &str, to: &str, old: &str, new: &str) -> std::fmt::Result {
    use similar::{DiffOp, group_diff_ops, udiff::UnifiedDiffHunk};
    use std::fmt::Write;

    let mut dst = PatchWriter(out);
    writeln!(dst, "--- {from}\n+++ {to}")?;
    if let Some(edit) = line::Replacement::find(old, new) {
        return edit.write(&mut dst);
    }
    let change = similar::TextDiff::configure()
        .timeout(Duration::from_millis(120))
        .diff_lines(old, new);
    let mut ops = change.ops().to_vec();
    // When compacting repeated lines, similar 2.7 can leave the *empty*
    // side of a delete/insert at its pre-compaction position. That side
    // supplies no bytes but still determines a hunk's first or last offset.
    // Derive it from the preceding operation. Never adjust an imported diff.
    let (mut before, mut after) = (0, 0);
    for op in &mut ops {
        match op {
            DiffOp::Delete { new_index, .. } => *new_index = after,
            DiffOp::Insert { old_index, .. } => *old_index = before,
            _ => {}
        }
        before = op.old_range().end;
        after = op.new_range().end;
    }
    for group in group_diff_ops(ops, 3) {
        write!(dst, "{}", UnifiedDiffHunk::new(group, &change, true))?;
    }
    Ok(())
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
    parse(scope, base, patch, Direction::Forward)
}

/// Read only the frozen forward patch in reverse to recover old bytes
/// from an independently matched postimage. This direction is internal only.
pub(crate) fn recover_base(scope: &Scope, candidate: &Files, forward: &str) -> Result<Files> {
    let original = parse(scope, candidate, forward, Direction::RecoverBase)?;
    if scope.version(&original)? != scope.revision
        || apply(scope, &original, forward)? != *candidate
    {
        return Err(Problem::recovery(
            "Cannot reproduce the original and selected revision from the stored patch.",
        ));
    }
    Ok(original)
}

#[derive(Clone, Copy, PartialEq)]
enum Direction {
    Forward,
    RecoverBase,
    GeneratedUndo,
}

fn parse(scope: &Scope, base: &Files, patch: &str, direction: Direction) -> Result<Files> {
    let unsupported = || {
        Problem::blocked(
            "Use exact unified hunks on selected editable files. Creation and deletion need exact grants. No extra paths, mode changes or binary patches.",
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
        let deleting = git.is_some() && lines.next_if_eq(&"deleted file mode 100644\n").is_some();
        let index = if git.is_some() {
            lines.next_if(|s| s.starts_with("index "))
        } else {
            None
        };
        let from = lines.next().ok_or_else(unsupported)?;
        let to = lines.next().ok_or_else(unsupported)?;
        let undo = direction == Direction::GeneratedUndo;
        let old = if to == "+++ /dev/null\n" {
            from.strip_prefix("--- a/")
        } else {
            to.strip_prefix("+++ b/")
        }
        .and_then(|s| s.strip_suffix('\n'))
        .ok_or_else(unsupported)?;
        let entry = scope.entries.get(old).ok_or_else(unsupported)?;
        // RecoverBase consumes a frozen forward diff, whereas GeneratedUndo
        // is a separately generated reverse diff. Check both header sides.
        let (has_from, has_to) = file_sides(entry, undo);
        if !seen.insert(old)
            || !entry.writable
            || (undo && git.is_some())
            || if has_from {
                from != format!("--- a/{old}\n")
            } else {
                from != "--- /dev/null\n"
            }
            || if has_to {
                to != format!("+++ b/{old}\n")
            } else {
                to != "+++ /dev/null\n"
            }
            || (git.is_some() && (creating == has_from || deleting == has_to))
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
                || deleting && (!y.bytes().all(|b| b == b'0') || x.bytes().all(|b| b == b'0'))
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
        let (source, target) = file_sides(entry, direction != Direction::Forward);
        if entry.present(text) != source {
            return Err(conflict());
        }
        // A 128 KiB newline-only source would need a 2 MiB slice table.
        // Hunks are monotonically ordered, so one cursor is enough.
        let mut src = text.as_ref();
        let line_count = memchr::memchr_iter(b'\n', src.as_bytes()).count()
            + usize::from(!src.is_empty() && !src.ends_with('\n'));
        let mut next = String::with_capacity(text.len());
        let (mut taken, mut written) = (0, 0);
        let mut hunks = 0;
        while let Some(h) = lines.next_if(|s| s.starts_with("@@ ")) {
            hunks += 1;
            let (at, del, dst, add) = header(h).ok_or_else(unsupported)?;
            let (at, del, dst, add) = if direction == Direction::RecoverBase {
                (dst, add, at, del)
            } else {
                (at, del, dst, add)
            };
            if entry.removable()
                && (hunks != 1
                    || at != 0
                    || dst != 0
                    || (target && (del != 0 || add == 0))
                    || (!target && (del != line_count || add != 0)))
            {
                return Err(unsupported());
            }
            if at < taken || at + del > line_count || written + at - taken != dst || del + add == 0
            {
                return Err(conflict());
            }
            // Copy unchanged runs in bulk, including a possible unterminated
            // last line. Every line *in* a hunk is still matched separately.
            let offset = if at == line_count {
                src.len()
            } else {
                line::after_breaks(src, at - taken).ok_or_else(conflict)?
            };
            next.push_str(&src[..offset]);
            src = &src[offset..];
            taken = at;
            written = dst;
            while taken < at + del || written < dst + add {
                let line = lines.next().ok_or_else(unsupported)?;
                let kind = match (direction, line.as_bytes()[0]) {
                    (Direction::RecoverBase, b'-') => b'+',
                    (Direction::RecoverBase, b'+') => b'-',
                    (_, other) => other,
                };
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
                    if taken >= at + del || src.split_inclusive('\n').next() != Some(v) {
                        return Err(conflict());
                    }
                    src = &src[v.len()..];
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
        next.push_str(src);
        if next == text.as_ref() || entry.present(&next) != target {
            return Err(unsupported());
        }
        result.insert(old.into(), next.into());
    }
    if seen.is_empty() {
        return Err(unsupported());
    }
    Ok(result)
}
