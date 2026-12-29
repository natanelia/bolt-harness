//! Task-local JSON fragments. No state lives in a process-wide prompt cache.
//! Only the trusted serializer can create a fragment. Untrusted text always
//! goes through serde_json, including when quoted a second time on the wire.
use serde_json::{Value, json};
use std::{
    cell::OnceCell,
    collections::VecDeque,
    io::{self, Write},
};

pub const CONTEXT: usize = 54 * 1024;
const BODY: usize = 128 * 1024;
const COUNT: usize = 8;

#[derive(Default, Eq, PartialEq)]
pub enum Tracking {
    #[default]
    None,
    Single(usize),
    Ranges(Vec<usize>),
}

impl From<Option<usize>> for Tracking {
    fn from(index: Option<usize>) -> Self {
        index.map_or(Self::None, Self::Single)
    }
}

impl Tracking {
    fn refresh(
        &mut self,
        view: &mut Value,
        update: &mut impl FnMut(usize, &mut Value) -> bool,
    ) -> bool {
        match self {
            Self::None => false,
            Self::Single(index) => update(*index, view),
            Self::Ranges(indices) => {
                // Keep one complete response in the prompt. Reissue each
                // surviving member independently with a current handle.
                let Some(rows) = view["result"]["ranges"].as_array_mut() else {
                    return false;
                };
                if rows.len() != indices.len() {
                    return false;
                }
                rows.clear();
                let mut base = Value::Null;
                let count = indices.len();
                indices.retain(|&i| {
                    let mut member = json!({});
                    if !update(i, &mut member) {
                        return false;
                    }
                    base = member["base"].take();
                    rows.push(member["result"].take());
                    true
                });
                if indices.is_empty() {
                    return false;
                }
                view["base"] = base;
                if indices.len() < count {
                    let prior = view["result"]["omitted_stale"].as_u64().unwrap_or(0);
                    view["result"]["omitted_stale"] = json!(prior + (count - indices.len()) as u64);
                }
                true
            }
        }
    }
}

struct Observation {
    lookup: Tracking,
    encoded: Box<str>,
}

#[derive(Default)]
pub struct History {
    rows: VecDeque<Observation>,
    bytes: usize,
    repeated_read: bool,
}

pub struct Prompt {
    wire: String,
    start: usize,
    // Offset in content, recorded by the serializer, never inferred from
    // a delimiter which can occur in untrusted source or conversation.
    project_end: Option<usize>,
}

impl Prompt {
    pub fn as_str(&self) -> &str {
        &self.wire
    }
    pub fn content(&self) -> &str {
        &self.wire[self.start..self.wire.len() - 1]
    }
    /// Split only a project prompt. Both pieces remain untrusted user data.
    pub fn project_parts(&self) -> Option<(&str, &str)> {
        Some(self.content().split_at(self.project_end?))
    }
    pub fn into_string(self) -> String {
        self.wire
    }
}

impl History {
    fn payload(&self) -> usize {
        self.bytes + self.rows.len().saturating_sub(1)
    }
    fn evict(&mut self) {
        let old = self.rows.pop_front().expect("nonempty observation window");
        self.bytes -= old.encoded.len();
    }

    pub fn push(&mut self, lookup: impl Into<Tracking>, view: &Value) -> Option<usize> {
        self.push_result(lookup.into(), view, false)
    }

    /// A read still ran, and its full size is charged to the tool. Only the
    /// projection may move an identical, individually tracked result. Keeping
    /// it last preserves the mandatory newest result under context pressure.
    pub fn push_result(&mut self, lookup: Tracking, view: &Value, repeated: bool) -> Option<usize> {
        let encoded = serde_json::to_string(view).ok()?;
        let length = encoded.len();
        if length > CONTEXT {
            return None;
        }
        self.repeated_read = false;
        if repeated
            && !matches!(lookup, Tracking::None)
            && view["op"] == "inspect"
            && view["result"].get("rejected").is_none()
            && let Some(i) = self
                .rows
                .iter()
                .rposition(|old| old.lookup == lookup && &*old.encoded == encoded.as_str())
        {
            let latest = self.rows.remove(i)?;
            self.rows.push_back(latest);
            self.repeated_read = true;
            return Some(length);
        }
        let encoded = encoded.into_boxed_str();
        while self.rows.len() >= COUNT || self.bytes + self.rows.len() + length > CONTEXT {
            self.evict();
        }
        self.bytes += length;
        self.rows.push_back(Observation { lookup, encoded });
        Some(length)
    }

    /// Only a new private revision can cause an old observation to be
    /// decoded again. Discard untracked results and reissue current handles.
    pub fn refresh(&mut self, mut update: impl FnMut(usize, &mut Value) -> bool) {
        self.bytes = 0;
        self.repeated_read = false;
        self.rows.retain_mut(|row| {
            if matches!(row.lookup, Tracking::None) {
                return false;
            }
            let Ok(mut view) = serde_json::from_str(&row.encoded) else {
                return false;
            };
            if !row.lookup.refresh(&mut view, &mut update) {
                return false;
            }
            let Ok(encoded) = serde_json::to_string(&view) else {
                return false;
            };
            self.bytes += encoded.len();
            row.encoded = encoded.into_boxed_str();
            true
        });
        while self.payload() > CONTEXT {
            self.evict();
        }
    }

    /// Keep the complete mandatory state and the most recent observation.
    /// Each older result is removable only as a complete unit. Keep the
    /// original serializer order within each group, and for all clients
    /// without a project permissions envelope.
    pub fn render(
        &mut self,
        mut fields: Value,
        policy: &str,
        optional: impl FnOnce(&mut Value, usize),
    ) -> Option<Prompt> {
        fields.as_object_mut()?.insert("recent".into(), json!([]));
        if self.repeated_read {
            fields["unchanged_read"] = true.into();
        }
        let mut base = Length(0);
        serde_json::to_writer(&mut base, &fields).ok()?;
        let capacity = CONTEXT.checked_sub(base.0)?;
        while self.payload() > capacity {
            if self.rows.len() <= 1 {
                return None;
            }
            self.evict();
        }
        optional(&mut fields, capacity - self.payload());
        let mut out = Vec::with_capacity(policy.len() + 2 + base.0 + self.payload() + 256);
        out.extend_from_slice(policy.as_bytes());
        out.push(b'\n');
        let start = out.len();
        out.push(b'{');
        // In project chat the folder and policy often outlive the goal,
        // and earlier evidence usually outlives a decision. Appending a
        // hint or changing a quota must not disturb their common prefix.
        // Partition without a second map or copying serialized values.
        let members = fields.as_object()?;
        let project = members.contains_key("permissions");
        let sandboxed = members
            .get("permissions")
            .is_some_and(|p| p["sandboxed"] == true);
        let group = |key: &str| match key {
            _ if !project => 0,
            "conversation" | "goal" => 1,
            // Project catalogs are sealed once. A sandbox lists open
            // copies, so each read can change it. Keep this live inventory
            // after the breakpoint and prior evidence on every turn.
            "files" | "omissions" if sandboxed => 3,
            "base" | "checks" | "recent" => 2,
            "guidance"
            | "pending"
            | "remaining_decisions"
            | "remaining_edits"
            | "response"
            | "unchanged_read" => 3,
            _ => 0,
        };
        let groups = if project { 4 } else { 1 };
        let ordered =
            (0..groups).flat_map(|i| members.iter().filter(move |(key, _)| group(key) == i));
        let mut project_end = None;
        for (i, (key, item)) in ordered.enumerate() {
            if i != 0 {
                out.push(b',');
            }
            if project && project_end.is_none() && group(key) >= 2 {
                project_end = Some(out.len() - start);
            }
            serde_json::to_writer(&mut out, key).ok()?;
            out.push(b':');
            if key == "recent" {
                out.push(b'[');
                for (j, row) in self.rows.iter().enumerate() {
                    if j != 0 {
                        out.push(b',');
                    }
                    out.extend_from_slice(row.encoded.as_bytes());
                }
                out.push(b']');
            } else {
                serde_json::to_writer(&mut out, item).ok()?;
            }
        }
        out.push(b'}');
        if out.len() - start > CONTEXT {
            return None;
        }
        out.push(b'\n');
        Some(Prompt {
            wire: String::from_utf8(out).ok()?,
            start,
            project_end,
        })
    }
}

/// Bound a model-facing group's hit lists independently. Never truncate a
/// line citation, occurrence count, or another literal's preview. Attached
/// streams have separate page limits and retain the usual 24 hits per term.
pub fn bound_search(result: &mut Value) {
    const MAX_HITS_BYTES: usize = 8 * 1024;
    let hits = result["hits"].as_array_mut().expect("search result");
    // A unique line always fits, and absence has no preview.
    if hits.len() <= 1 {
        return;
    }
    let mut bytes = Length(2);
    for i in 0..hits.len() {
        bytes.0 += usize::from(i > 0);
        serde_json::to_writer(&mut bytes, &hits[i]).expect("bounded hit");
        if bytes.0 > MAX_HITS_BYTES {
            hits.truncate(i);
            result["truncated"] = Value::Bool(true);
            return;
        }
    }
}

struct Length(usize);
impl Write for Length {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        self.0 += data.len();
        Ok(data.len())
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

/// Compiled on first use and dropped with a single authenticated client.
/// The fixed shell never contains a user prompt or project bytes.
/// The serialized frame is reusable only for the same tool inventory.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ToolSet {
    pub project_chat: bool,
    pub guided: bool,
    pub read_only: bool,
    pub deletion: bool,
    pub code: bool,
    pub extensions: bool,
    pub mcp: bool,
    pub skill_slots: u8,
}

impl ToolSet {
    pub fn new(read_only: bool, deletion: bool) -> Self {
        Self {
            read_only,
            project_chat: false,
            guided: false,
            deletion: deletion && !read_only,
            code: false,
            extensions: false,
            mcp: false,
            skill_slots: 0,
        }
    }

    pub fn optional(&self) -> bool {
        self.code || self.extensions || self.mcp
    }
}

// The stand-alone codec comparison also exercises the original two schemas.
impl From<bool> for ToolSet {
    fn from(read_only: bool) -> Self {
        Self::new(read_only, false)
    }
}

#[derive(Default)]
pub struct Codec(OnceCell<Frame>);

struct Frame {
    tools: ToolSet,
    slot: &'static str,
    before: Box<str>,
    after: Box<str>,
}

impl Frame {
    fn compile(tools: ToolSet, slot: &'static str, mut template: Value) -> Option<Self> {
        // This value is used only in the trusted, empty template. Exactly one
        // encoded occurrence is required before accepting a split.
        const MARKER: &str = "\0bolt.prompt.slot/1\0";
        let value = template.pointer_mut(slot)?;
        if !value.is_null() {
            return None;
        }
        *value = Value::String(MARKER.into());
        let serialized = serde_json::to_string(&template).ok()?;
        let marker = serde_json::to_string(MARKER).ok()?;
        let (before, after) = serialized.split_once(&marker)?;
        if after.contains(&marker) || serialized.len() > BODY {
            return None;
        }
        Some(Self {
            tools,
            slot,
            before: before.into(),
            after: after.into(),
        })
    }
}

impl Codec {
    pub fn render(
        &self,
        tools: impl Into<ToolSet>,
        slot: &'static str,
        payload: &str,
        template: impl FnOnce() -> Value,
    ) -> Option<String> {
        self.render_json(tools, slot, payload, payload.len(), template)
    }

    /// Encode a borrowed message directly into the same bounded request.
    /// The hint only estimates capacity. The writer enforces the actual
    /// byte limit, including escaping and all enclosing JSON.
    pub fn render_json<T: serde::Serialize + ?Sized>(
        &self,
        tools: impl Into<ToolSet>,
        slot: &'static str,
        payload: &T,
        content_bytes: usize,
        template: impl FnOnce() -> Value,
    ) -> Option<String> {
        let tools = tools.into();
        if self.0.get().is_none() {
            self.0.set(Frame::compile(tools, slot, template())?).ok()?;
        }
        let frame = self.0.get()?;
        if frame.slot != slot || frame.tools != tools {
            return None;
        }
        let end = BODY.checked_sub(frame.after.len())?;
        let min = frame
            .before
            .len()
            .checked_add(content_bytes)?
            .checked_add(2)?;
        if min > end {
            return None;
        }
        // Ordinary code pages contain escaped quotes and newlines. Leave
        // a small proportional allowance, then grow in bounded steps for
        // denser escaping. Neither choice changes the accepted byte limit.
        let mut buf = Bounded {
            data: Vec::with_capacity(
                (min + frame.after.len() + (content_bytes / 16).max(1024)).min(BODY),
            ),
            limit: end,
        };
        buf.data.extend_from_slice(frame.before.as_bytes());
        serde_json::to_writer(&mut buf, payload).ok()?;
        buf.limit = BODY;
        buf.write_all(frame.after.as_bytes()).ok()?;
        String::from_utf8(buf.data).ok()
    }
}

struct Bounded {
    data: Vec<u8>,
    limit: usize,
}
impl Write for Bounded {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.len() > self.limit - self.data.len() {
            return Err(io::ErrorKind::FileTooLarge.into());
        }
        if self.data.len() + bytes.len() > self.data.capacity() {
            let next = (self.data.capacity() + self.data.capacity() / 2)
                .max(self.data.len() + bytes.len())
                .min(BODY);
            self.data
                .try_reserve_exact(next - self.data.len())
                .map_err(|_| io::ErrorKind::OutOfMemory)?;
        }
        self.data.extend_from_slice(bytes);
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn render(h: &mut History, fixed: Value) -> Option<String> {
        h.render(fixed, "policy", |_, _| ())
            .map(Prompt::into_string)
    }

    #[test]
    fn an_inspection_group_keeps_only_reissued_ranges_across_revisions() {
        let mut h = History::default();
        let entry =
            json!({"op":"inspect","base":"r0","result":{"ranges":["old A","old B","old C"]}});
        h.push(Tracking::Ranges(vec![4, 5, 6]), &entry).unwrap();
        for rev in 1..=3 {
            h.refresh(|index, view| {
                if index >= 7 - rev {
                    return false;
                }
                view["base"] = json!(format!("r{rev}"));
                view["result"] = json!(format!("new {index} on {rev}"));
                true
            });
            let wire = render(&mut h, json!({})).unwrap();
            assert!(!wire.contains("old"));
            if rev == 3 {
                assert!(h.rows.is_empty());
            } else {
                assert_eq!(h.rows.len(), 1);
                let row: Value = serde_json::from_str(&h.rows[0].encoded).unwrap();
                assert_eq!(row["base"], format!("r{rev}"));
                assert_eq!(row["result"]["omitted_stale"], rev);
                assert_eq!(row["result"]["ranges"].as_array().unwrap().len(), 3 - rev);
                assert_eq!(row["result"]["ranges"][0], format!("new 4 on {rev}"));
            }
        }
    }

    #[test]
    fn an_identical_reread_is_current_once_without_displacing_other_evidence() {
        let mut h = History::default();
        let big =
            json!({"op":"inspect","base":"r1","result":{"span":"s1","text":"☄".repeat(8000)}});
        let n = h.push(Some(1), &big).unwrap();
        let other = json!({"op":"inspect","base":"r1","result":{"text":"a".repeat(16000)}});
        h.push(Some(2), &other).unwrap();
        let bytes = h.payload();
        let mut previous = String::new();
        for _ in 0..10 {
            assert_eq!(h.push_result(Tracking::Single(1), &big, true), Some(n));
            let prompt = h.render(json!({}), "policy", |_, _| {}).unwrap();
            let parsed: Value = serde_json::from_str(prompt.content()).unwrap();
            assert_eq!(parsed["recent"], json!([other, big]));
            assert_eq!(parsed["unchanged_read"], true);
            assert_eq!(h.payload(), bytes);
            if !previous.is_empty() {
                assert_eq!(prompt.content(), previous);
            }
            previous = prompt.content().into();
        }
        h.refresh(|_, _| false);
        assert_eq!(
            render(&mut h, json!({})).unwrap(),
            "policy\n{\"recent\":[]}\n"
        );
    }

    #[test]
    fn only_equal_tracked_successful_reads_can_collapse() {
        let a =
            json!({"op":"inspect","base":"r1","result":{"ranges":[{"span":"s1"},{"span":"s2"}]}});
        let mut h = History::default();
        h.push(Tracking::Ranges(vec![1, 2]), &a).unwrap();
        h.push_result(Tracking::Ranges(vec![1, 2]), &a, true)
            .unwrap();
        assert_eq!(h.rows.len(), 1);
        h.push_result(Tracking::Ranges(vec![2, 1]), &a, true)
            .unwrap();
        let mut b = a.clone();
        b["base"] = json!("r2");
        h.push_result(Tracking::Ranges(vec![1, 2]), &b, true)
            .unwrap();
        b["result"]["ranges"][1]["span"] = json!("s3");
        h.push_result(Tracking::Ranges(vec![1, 2]), &b, true)
            .unwrap();
        h.push_result(Tracking::Ranges(vec![1, 2]), &b, false)
            .unwrap();
        assert_eq!(h.rows.len(), 5);
        assert!(!h.repeated_read);
        for payload in [
            json!({"op":"inspect","result":{"rejected":"read"}}),
            json!({"op":"run","result":123}),
            json!({"op":"change","result":false}),
            a,
        ] {
            let mut h = History::default();
            for _ in 0..2 {
                let lookup = if payload.get("base").is_some() {
                    Tracking::None
                } else {
                    Tracking::Single(1)
                };
                h.push_result(lookup, &payload, true).unwrap();
            }
            assert!(!h.repeated_read);
            assert_eq!(h.rows.len(), 2);
        }
    }

    #[test]
    fn canonical_request_for_every_byte_and_mixed_observation_window() {
        let special: String = (0..=127).map(char::from).collect();
        let sample = format!("{special}ß 🦀 🇱🇹\u{2028}\u{feff}\n\"");
        let mut h = History::default();
        let mut rows = VecDeque::new();
        for i in 0..40 {
            let observation = json!({"op":"inspect","base":"r0","result":{
                "text":sample.repeat((i*13)%45),"span":format!("s{i}")}});
            assert!(h.push(Some(i), &observation).is_some());
            rows.push_back(observation);
            let mut core = json!({"mode":"ask","goal":sample,"remaining_edits":0,"z":true});
            let expected = loop {
                core["recent"] = json!(rows);
                let raw = serde_json::to_string(&core).unwrap();
                if raw.len() <= CONTEXT && rows.len() <= COUNT {
                    break raw;
                }
                rows.pop_front();
            };
            core.as_object_mut().unwrap().remove("recent");
            let actual = h
                .render(core, "policy", |_, free| {
                    assert_eq!(free, CONTEXT - expected.len())
                })
                .unwrap();
            assert_eq!(actual.content(), expected);
            assert_eq!(actual.as_str(), format!("policy\n{expected}\n"));
            assert!(h.payload() <= CONTEXT);
            assert_eq!(h.rows.len(), rows.len());
        }
    }

    #[test]
    fn chat_preserves_equal_prefixes_without_padding_or_losing_changed_fields() {
        let fields = json!({
            "catalog":{"total":300,"partial":true},
            "files":[{"path":"scope.py","bytes":23,"editable":false}],
            "mode":"ask","permissions":{"live":false,"project_edits":false},
            "base":"r0","checks":null,"goal":"What is the limit?","omissions":2,
            "remaining_decisions":2,"remaining_edits":0,"extra":["☄", "\t", true]
        });
        let mut h = History::default();
        let read = json!({"op":"inspect","result":{"text":"\\\n\"🙂".repeat(900)}});
        h.push(Some(1), &read).unwrap();
        let build = |h: &mut History, mut value: Value| {
            let mut base = value.clone();
            base["recent"] = json!([read]);
            let prompt = h.render(value.take(), "policy", |_, _| ()).unwrap();
            let body = prompt.content();
            assert_eq!(serde_json::from_str::<Value>(body).unwrap(), base);
            assert_eq!(body.len(), serde_json::to_vec(&base).unwrap().len());
            body.to_owned()
        };
        let a = build(&mut h, fields.clone());
        let mut next = fields.clone();
        next["guidance"] = json!("narrow the question");
        next["remaining_decisions"] = json!(1);
        let b = build(&mut h, next);
        assert!(b.starts_with(a.split_once(r#","remaining_decisions""#).unwrap().0));
        let mut followup = fields.clone();
        followup["conversation"] = json!({"previous":[{"request":"Where?"}]});
        followup["goal"] = json!("Why?");
        let c = build(&mut h, followup);
        let before_goal = a.split_once(r#","goal""#).unwrap().0;
        assert!(before_goal.contains("scope.py") && before_goal.contains("permissions"));
        assert!(c.starts_with(before_goal));
        let mut new_rights = fields.clone();
        new_rights["permissions"]["live"] = true.into();
        assert!(!build(&mut h, new_rights).starts_with(before_goal));
    }

    #[test]
    fn sandbox_keeps_changing_copies_out_of_the_cached_project_prefix() {
        let mut h = History::default();
        let mut fields = json!({"permissions":{"sandboxed":true,"project_edits":false},
            "files":[],"omissions":0,"base":"r0","goal":"Compare two files","checks":null});
        let a = h.render(fields.clone(), "policy", |_, _| ()).unwrap();
        fields["files"] = json!([{"copy":"folder1/é.py", "path":"/app/é.py"}]);
        fields["omissions"] = json!(1);
        fields["base"] = json!("r1");
        let b = h.render(fields.clone(), "policy", |_, _| ()).unwrap();
        let (stable, live) = b.project_parts().unwrap();
        assert_eq!(stable, a.project_parts().unwrap().0);
        assert!(live.starts_with(r#""base":"r1""#) && live.contains("é.py"));
        fields["recent"] = json!([]);
        assert_eq!(serde_json::from_str::<Value>(b.content()).unwrap(), fields);
        assert_eq!(
            b.content().len(),
            serde_json::to_vec(&fields).unwrap().len()
        );
    }

    #[test]
    fn grouped_hit_budgets_count_escaped_bytes_without_dropping_matches() {
        let hit = json!({"path":"x".repeat(384),"line":1,"byte":0,"excerpt":"\\".repeat(96)});
        let mut result = json!({"matches":24,"truncated":false,"hits":vec![&hit;24]});
        bound_search(&mut result);
        let mut items = result["hits"].as_array().unwrap().clone();
        assert!(!items.is_empty());
        assert!(serde_json::to_vec(&items).unwrap().len() <= 8 * 1024);
        items.push(hit);
        assert!(serde_json::to_vec(&items).unwrap().len() > 8 * 1024);
        assert_eq!(result["matches"], 24);
        assert_eq!(result["truncated"], true);
        for mut short in [
            json!({"matches":0,"hits":[]}),
            json!({"matches":1,"hits":[{}],"citation":{"span":"s1"}}),
        ] {
            let original = short.clone();
            bound_search(&mut short);
            assert_eq!(short, original);
        }
    }

    #[test]
    fn preserve_whole_latest_result_and_mandatory_fields_or_stop() {
        let mut h = History::default();
        let fixed = json!({"goal":"always present","pending":"explain","remaining_edits":0});
        let length = render(&mut h, fixed.clone()).unwrap().len() - "policy\n\n".len();
        let n = CONTEXT - length - 2;
        h.push(None, &json!("prior")).unwrap();
        h.push(None, &json!("a".repeat(n))).unwrap();
        assert_eq!(
            render(&mut h, fixed.clone()).unwrap().len(),
            CONTEXT + "policy\n\n".len()
        );
        assert_eq!(h.rows.len(), 1);
        assert!(
            h.render(fixed.clone(), "policy", |fields, _| fields["extra"] =
                json!(1))
                .is_none()
        );
        h.push(None, &json!("a".repeat(n + 1))).unwrap();
        assert!(render(&mut h, fixed).is_none());
        assert!(h.push(None, &json!("x".repeat(CONTEXT))).is_none());
        let huge = json!({"goal":"x".repeat(CONTEXT)});
        assert!(render(&mut History::default(), huge).is_none());
    }

    #[test]
    fn refreshing_drops_untracked_and_invalidated_fragments_before_next_turn() {
        let mut h = History::default();
        for id in [None, Some(1), Some(2)] {
            h.push(id, &json!({"payload":"retire","id":id})).unwrap();
        }
        h.refresh(|i, value| {
            value["payload"] = json!("updated");
            i == 2
        });
        let raw = h
            .render(json!({"goal":"next"}), "rules", |v, _| {
                v["guidance"] = json!("try here")
            })
            .unwrap();
        assert_eq!(
            raw.content(),
            json!({"goal":"next","guidance":"try here","recent":[{"payload":"updated","id":2}]})
                .to_string()
        );
        assert!(!raw.as_str().contains("retire"));
    }

    #[test]
    fn reuse_a_client_frame_without_freezing_payloads_or_changing_escaping() {
        let shell = json!({"model":"m","messages":[{"content":[{"text":null}]}],"nested":{"a":[1,null,true,""]}});
        let slot = "/messages/0/content/0/text";
        let codec = Codec::default();
        let mut called = 0;
        for text in [
            "",
            "a",
            "\r\n\u{1b}𝄞\\\t\"",
            "\0bolt.prompt.slot/1\0",
            &"λ".repeat(25000),
        ] {
            let actual = codec
                .render(false, slot, text, || {
                    called += 1;
                    shell.clone()
                })
                .unwrap();
            let mut reference = shell.clone();
            *reference.pointer_mut(slot).unwrap() = json!(text);
            assert_eq!(actual, serde_json::to_string(&reference).unwrap());
        }
        assert_eq!(called, 1);
        assert!(codec.render(true, slot, "", || panic!()).is_none());
        assert!(
            codec
                .render(ToolSet::new(false, true), slot, "", || panic!())
                .is_none()
        );
        assert!(
            codec
                .render(false, "/nested/a/1", "", || panic!())
                .is_none()
        );
        let invalid = Codec::default();
        assert!(
            invalid
                .render(true, "/absent", "", || shell.clone())
                .is_none()
        );
        assert!(
            invalid
                .render(true, "/model", "", || shell.clone())
                .is_none()
        );
        assert!(
            invalid
                .render(
                    true,
                    "/x",
                    "",
                    || json!({"x":null,"other":"\0bolt.prompt.slot/1\0"})
                )
                .is_none()
        );
    }

    #[test]
    fn enforce_limit_after_escaping_and_include_frame_end() {
        let codec = Codec::default();
        let fill =
            |s: &str| codec.render(false, "/input", s, || json!({"input":null,"z":"trailer"}));
        let allowance = BODY - fill("").unwrap().len();
        assert_eq!(fill(&"x".repeat(allowance)).unwrap().len(), BODY);
        assert!(fill(&"x".repeat(allowance + 1)).is_none());
        assert!(fill(&"\0".repeat(allowance / 6 + 1)).is_none());
        let quoted = "\"".repeat(allowance / 2);
        assert!(fill(&quoted).is_some());
        assert!(fill(&(quoted + "\"")).is_none());
    }
}
