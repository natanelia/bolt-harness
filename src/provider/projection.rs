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

struct Observation {
    lookup: Option<usize>,
    encoded: Box<str>,
}

#[derive(Default)]
pub struct History {
    rows: VecDeque<Observation>,
    bytes: usize,
}

pub struct Prompt {
    wire: String,
    start: usize,
}

impl Prompt {
    pub fn as_str(&self) -> &str {
        &self.wire
    }
    pub fn content(&self) -> &str {
        &self.wire[self.start..self.wire.len() - 1]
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

    pub fn push(&mut self, lookup: Option<usize>, view: &Value) -> Option<usize> {
        let encoded = serde_json::to_string(view).ok()?.into_boxed_str();
        let length = encoded.len();
        if length > CONTEXT {
            return None;
        }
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
        self.rows.retain_mut(|row| {
            let Some(index) = row.lookup else {
                return false;
            };
            let Ok(mut view) = serde_json::from_str(&row.encoded) else {
                return false;
            };
            if !update(index, &mut view) {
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
    /// Each older result is removable only as a complete unit. Member order
    /// exactly follows serde_json::Value for the unfragmented version.
    pub fn render(
        &mut self,
        mut fields: Value,
        policy: &str,
        optional: impl FnOnce(&mut Value, usize),
    ) -> Option<Prompt> {
        fields.as_object_mut()?.insert("recent".into(), json!([]));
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
        for (i, (key, item)) in fields.as_object()?.iter().enumerate() {
            if i != 0 {
                out.push(b',');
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
#[derive(Default)]
pub struct Codec(OnceCell<Frame>);

struct Frame {
    read_only: bool,
    slot: &'static str,
    before: Box<str>,
    after: Box<str>,
}

impl Frame {
    fn compile(read_only: bool, slot: &'static str, mut template: Value) -> Option<Self> {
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
            read_only,
            slot,
            before: before.into(),
            after: after.into(),
        })
    }
}

impl Codec {
    pub fn render(
        &self,
        read_only: bool,
        slot: &'static str,
        payload: &str,
        template: impl FnOnce() -> Value,
    ) -> Option<String> {
        if self.0.get().is_none() {
            self.0
                .set(Frame::compile(read_only, slot, template())?)
                .ok()?;
        }
        let frame = self.0.get()?;
        if frame.slot != slot || frame.read_only != read_only {
            return None;
        }
        let end = BODY.checked_sub(frame.after.len())?;
        let min = frame
            .before
            .len()
            .checked_add(payload.len())?
            .checked_add(2)?;
        if min > end {
            return None;
        }
        // Ordinary code pages contain escaped quotes and newlines. Leave
        // a small proportional allowance, then grow in bounded steps for
        // denser escaping. Neither choice changes the accepted byte limit.
        let mut buf = Bounded {
            data: Vec::with_capacity(
                (min + frame.after.len() + (payload.len() / 16).max(1024)).min(BODY),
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
