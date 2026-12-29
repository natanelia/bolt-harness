//! Bounded, single-turn JSON Lines receiver for the optional CLI adapter.
//! Decoding happens on the drain thread. An event can never dispatch work.
//! Only clean EOF and a matching exit can release the final envelope.
use super::super::{ACTION_BYTES, Action, RESPONSE_BYTES, provider_error};
use crate::{
    problem::{Problem, Result},
    store::Usage,
};
use serde::Deserialize;
use std::collections::BTreeMap;

const MAX_ITEMS: usize = 128;
const MAX_EVENTS: usize = 512;
const MAX_FRAME: usize = 96 * 1024;
const MAX_ID: usize = 128;

fn incomplete() -> Problem {
    Problem::recovery(
        "Codex response was incomplete or unexpected. Usage is unconfirmed. No tool execution or automatic retry.",
    )
}

#[derive(Deserialize)]
struct Item<'a> {
    id: &'a str,
    #[serde(rename = "type")]
    kind: &'a str,
    text: Option<String>,
}

#[derive(Deserialize)]
struct Failure {
    message: String,
}

#[derive(Deserialize)]
struct Event<'a> {
    #[serde(rename = "type")]
    kind: &'a str,
    thread_id: Option<&'a str>,
    turn_id: Option<&'a str>,
    item: Option<Item<'a>>,
    usage: Option<Tokens>,
    error: Option<Failure>,
    message: Option<String>,
}

#[derive(Deserialize)]
pub(in crate::provider) struct Tokens {
    input_tokens: u64,
    cached_input_tokens: u64,
    output_tokens: u64,
}

pub(in crate::provider) enum Reply {
    Complete(String, Tokens),
    Failed(bool),
}

impl Reply {
    pub(in crate::provider) fn settle(
        self,
        exit: Option<i32>,
        usage: &mut Usage,
        metrics: &mut crate::runtime::Metrics,
    ) -> Result<String> {
        match (self, exit) {
            (Self::Complete(raw, tokens), Some(0)) => {
                // Charge a complete turn even when its proposed action has
                // a schema error. Incomplete transcripts cannot get here.
                usage.observe(
                    metrics,
                    crate::store::Tokens {
                        input: tokens.input_tokens,
                        output: tokens.output_tokens,
                        cached_input: Some(tokens.cached_input_tokens),
                        written_input: None,
                        write_lifetimes: None,
                        reasoning: None,
                    },
                )?;
                #[derive(Deserialize)]
                #[serde(deny_unknown_fields)]
                struct Envelope {
                    action: Action,
                }
                let envelope: Envelope = crate::wire::parse(raw.as_bytes()).map_err(|_| {
                    Problem::partial(
                        "Invalid Codex response. Return one action matching the supplied schema.",
                    )
                })?;
                Ok(serde_json::to_string(&envelope.action).unwrap())
            }
            (Self::Failed(auth), Some(code)) if code != 0 => Err(provider_error(if auth {
                "Codex rejected the ChatGPT session. Check nymcode login status and reauthenticate in the official CLI if needed. No fallback was used."
            } else {
                "Codex declined or failed the turn. No automatic retry or model switch."
            })),
            _ => Err(incomplete()),
        }
    }
}

fn valid_id(value: &str) -> bool {
    (1..=MAX_ID).contains(&value.len())
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-._:".contains(&b))
}

fn auth_error(message: &str) -> bool {
    [
        "unauthorized",
        "access token",
        "sign in",
        "authentication",
        "401",
    ]
    .iter()
    .any(|s| {
        message
            .as_bytes()
            .windows(s.len())
            .any(|w| w.eq_ignore_ascii_case(s.as_bytes()))
    })
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum Kind {
    Reasoning,
    Error,
    Message,
}

#[derive(Default)]
struct Turn {
    thread: Option<String>,
    active: bool,
    id: Option<String>,
    items: BTreeMap<String, (Kind, bool)>,
    message: Option<String>,
    auth: bool,
    error: bool,
    reply: Option<Reply>,
}

impl Turn {
    fn item(&mut self, event: &str, item: Item<'_>) -> Result<()> {
        let kind = match item.kind {
            "reasoning" => Kind::Reasoning,
            "error" => Kind::Error,
            "agent_message" => Kind::Message,
            _ => {
                return Err(Problem::recovery(
                    "Unexpected Codex tool activity. No further operations permitted.",
                ));
            }
        };
        if !valid_id(item.id) || self.message.is_some() {
            return Err(incomplete());
        }
        let completed = event == "item.completed";
        if let Some((start, done)) = self.items.get_mut(item.id) {
            if *done || *start != kind || event == "item.started" {
                return Err(incomplete());
            }
            *done = completed;
        } else {
            // A standalone item.completed is the common CLI wire form.
            if event == "item.updated" || self.items.len() == MAX_ITEMS {
                return Err(incomplete());
            }
            self.items.insert(item.id.to_owned(), (kind, completed));
        }
        match kind {
            Kind::Error => self.error = true,
            Kind::Message if completed => {
                let text = item.text.ok_or_else(incomplete)?;
                if text.len() > ACTION_BYTES + 1024 || self.items.values().any(|(_, done)| !done) {
                    return Err(incomplete());
                }
                self.message = Some(text);
            }
            _ => (),
        }
        Ok(())
    }

    fn frame(&mut self, line: &[u8]) -> Result<()> {
        if self.reply.is_some() {
            return Err(incomplete());
        }
        let e: Event<'_> = crate::wire::parse(line).map_err(|_| incomplete())?;
        if e.kind != "thread.started"
            && e.thread_id.is_some()
            && e.thread_id != self.thread.as_deref()
            || e.kind != "turn.started" && e.turn_id.is_some() && e.turn_id != self.id.as_deref()
            || e.usage.is_some() && e.kind != "turn.completed"
            || e.item.is_some()
                != matches!(e.kind, "item.started" | "item.updated" | "item.completed")
            || e.error.is_some() && e.kind != "turn.failed"
        {
            return Err(incomplete());
        }
        match e.kind {
            "thread.started" if self.thread.is_none() => {
                self.thread = Some(
                    e.thread_id
                        .filter(|v| valid_id(v))
                        .ok_or_else(incomplete)?
                        .into(),
                );
            }
            "turn.started" if self.thread.is_some() && !self.active => {
                if e.turn_id.is_some_and(|id| !valid_id(id)) {
                    return Err(incomplete());
                }
                self.active = true;
                self.id = e.turn_id.map(str::to_owned);
            }
            "item.started" | "item.updated" | "item.completed" if self.active => {
                self.item(e.kind, e.item.ok_or_else(incomplete)?)?;
            }
            "error" if self.active && self.message.is_none() => {
                self.error = true;
                self.auth |= auth_error(&e.message.ok_or_else(incomplete)?);
            }
            "turn.failed"
                if self.active
                    && self.message.is_none()
                    && self.items.values().all(|(_, done)| *done) =>
            {
                let error = e.error.ok_or_else(incomplete)?;
                self.reply = Some(Reply::Failed(self.auth || auth_error(&error.message)));
            }
            "turn.completed" if self.active && !self.error => {
                let tokens = e.usage.ok_or_else(incomplete)?;
                if tokens.input_tokens > 100_000_000
                    || tokens.output_tokens > 100_000_000
                    || tokens.cached_input_tokens > tokens.input_tokens
                {
                    return Err(incomplete());
                }
                self.reply = Some(Reply::Complete(
                    self.message.take().ok_or_else(incomplete)?,
                    tokens,
                ));
            }
            _ => return Err(incomplete()),
        }
        Ok(())
    }
}

#[derive(Default)]
pub(in crate::provider) struct Decoder {
    turn: Turn,
    frame: Vec<u8>,
    accepted: usize,
    events: usize,
    error: Option<Problem>,
}

impl Decoder {
    pub(in crate::provider) fn push(&mut self, mut bytes: &[u8]) {
        while !bytes.is_empty() && self.error.is_none() {
            let room = (MAX_FRAME - self.frame.len()).min(RESPONSE_BYTES - self.accepted);
            if room == 0 || self.events == MAX_EVENTS || self.turn.reply.is_some() {
                self.error = Some(incomplete());
                break;
            }
            let available = &bytes[..bytes.len().min(room)];
            let end = memchr::memchr(b'\n', available);
            let n = end.map_or(available.len(), |index| index + 1);
            let needed = self.frame.len() + n;
            if needed > self.frame.capacity() {
                let grow = needed.next_power_of_two().min(MAX_FRAME);
                self.frame.reserve_exact(grow - self.frame.len());
            }
            self.frame.extend_from_slice(&bytes[..n]);
            self.accepted += n;
            bytes = &bytes[n..];
            if end.is_some() {
                self.events += 1;
                self.error = self.turn.frame(&self.frame).err();
                self.frame.clear();
            }
        }
    }
    pub(in crate::provider) fn received(&self) -> u64 {
        self.accepted as u64
    }
    pub(in crate::provider) fn finish(self) -> Result<Reply> {
        if let Some(p) = self.error {
            return Err(p);
        }
        if !self.frame.is_empty() {
            return Err(incomplete());
        }
        self.turn.reply.ok_or_else(incomplete)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::problem::Status;
    use serde_json::json;
    const START: &str = "{\"type\":\"thread.started\",\"thread_id\":\"t1\"}\n{\"type\":\"turn.started\",\"turn_id\":\"a\"}\n";
    fn success() -> String {
        let text = json!({"action":{"op":"finish","answer":"café","refs":["s1"]}}).to_string();
        let message =
            json!({"type":"item.completed","item":{"type":"agent_message","id":"m1","text":text}});
        let usage = json!({"type":"turn.completed","usage":{"input_tokens":7,"output_tokens":3,"cached_input_tokens":2}});
        format!("{START}{message}\r\n{usage}\n")
    }
    #[test]
    fn every_split_is_identical_and_every_strict_prefix_is_unknown() {
        let stream = success();
        let bytes = stream.as_bytes();
        for n in 0..=bytes.len() {
            let mut decoder = Decoder::default();
            decoder.push(&bytes[..n]);
            decoder.push(&bytes[n..]);
            assert_eq!(decoder.received(), bytes.len() as u64);
            let mut ledger = Usage::default();
            let action = decoder
                .finish()
                .unwrap()
                .settle(
                    Some(0),
                    &mut ledger,
                    &mut crate::runtime::Metrics::default(),
                )
                .unwrap();
            assert!(action.contains("café"));
            assert_eq!(
                (
                    ledger.input_tokens,
                    ledger.output_tokens,
                    ledger.cached_input_tokens
                ),
                (7, 3, 2)
            );
            if n < bytes.len() {
                let mut short = Decoder::default();
                short.push(&bytes[..n]);
                assert!(short.finish().is_err());
            }
        }
    }

    #[test]
    fn frame_event_id_and_total_limits_are_independent() {
        let oversized = format!("{START}{}", "X".repeat(MAX_FRAME + 1));
        let mut decoder = Decoder::default();
        for page in oversized.as_bytes().chunks(1234) {
            decoder.push(page);
        }
        assert_eq!(decoder.frame.capacity(), MAX_FRAME);
        assert_eq!(decoder.received() as usize, START.len() + MAX_FRAME);
        assert!(decoder.finish().is_err());

        let mut decoder = Decoder::default();
        decoder.push(START.as_bytes());
        for i in 0..=MAX_ITEMS {
            let row =
                json!({"type":"item.completed","item":{"type":"reasoning","id":i.to_string()}});
            decoder.push(format!("{row}\n").as_bytes());
        }
        assert_eq!(decoder.turn.items.len(), MAX_ITEMS);
        assert!(decoder.finish().is_err());

        for (n, size, expected) in [(MAX_EVENTS + 1, 1, None), (6, 65536, Some(RESPONSE_BYTES))] {
            let mut decoder = Decoder::default();
            decoder.push(START.as_bytes());
            let row = format!("{}\n", json!({"type":"error","message":"-".repeat(size)}));
            for _ in 0..n {
                decoder.push(row.as_bytes());
            }
            if let Some(count) = expected {
                assert_eq!(decoder.accepted, count);
            } else {
                assert_eq!(decoder.events, MAX_EVENTS);
            }
            assert!(decoder.finish().is_err());
        }
    }

    #[test]
    fn no_ambiguous_or_contradictory_turn_is_billed_as_confirmed() {
        for stream in [
            success().replace("\"input_tokens\":7", "\"input_tokens\":1"),
            success().replace(
                "\"cached_input_tokens\":2",
                "\"cached_input_tokens\":\"wrong\"",
            ),
            success().replace("\"item.completed\"", "\"item.completed\",\"turn_id\":\"b\""),
            success().replace(
                "\"turn.completed\"",
                "\"turn.completed\",\"thread_id\":\"t2\"",
            ),
            success() + "{}\n",
            success() + " ",
            format!(
                "{START}{{\"type\":\"turn.failed\",\"error\":{{\"message\":\"unknown\"}}}}\n{{}}\n"
            ),
        ] {
            let mut parser = Decoder::default();
            parser.push(stream.as_bytes());
            let mut ledger = Usage::default();
            let err = parser
                .finish()
                .and_then(|s| {
                    s.settle(
                        Some(0),
                        &mut ledger,
                        &mut crate::runtime::Metrics::default(),
                    )
                })
                .unwrap_err();
            assert_eq!(err.status, Status::Unresolved);
            assert_eq!(ledger.reported_turns, 0);
        }
    }
}
