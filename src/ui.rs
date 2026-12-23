use crate::{
    problem::{Problem, Result, Status, short},
    provider::Session,
    sink::Sink,
    store::Receipt,
};
use serde_json::{Value, json};
use std::{
    io::IsTerminal,
    sync::mpsc::{Receiver, SyncSender},
};

enum Destination {
    Output(Sink),
    Connected {
        events: SyncSender<Value>,
        session: Option<Session>,
    },
}

pub struct Ui {
    destination: Destination,
    pub json: bool,
    color: bool,
    seq: u32,
    task: Option<String>,
    closed: bool,
}
fn printable(data: &str) -> String {
    let mut out = String::new();
    for ch in data.chars() {
        if (ch.is_control() && !matches!(ch, '\n' | '\t'))
            || matches!(ch,'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}')
        {
            out.extend(ch.escape_default());
        } else {
            out.push(ch);
        }
    }
    out
}

fn compact(v: &Value) -> String {
    let encoded = v.to_string();
    let mut preview = encoded.chars().take(140).collect::<String>();
    if preview.len() < encoded.len() {
        preview.push('…');
    }
    printable(&preview)
}

/// A case summary for the terminal. Keep full typed observations in JSON.
pub fn witness(grade: &crate::contract::Grade) -> String {
    let e = &grade.example;
    let name = e["name"].as_str().unwrap_or("example");
    if let (Some(path), Some(line)) = (e["path"].as_str(), e["line"].as_u64()) {
        let detail = e["diagnostic"]
            .as_str()
            .map(|v| {
                v.lines()
                    .filter(|s| !s.is_empty())
                    .take(5)
                    .map(|s| format!("\n              {}", printable(s)))
                    .collect::<String>()
            })
            .unwrap_or_default();
        return format!(
            "{} · {} · {} line {}{}",
            printable(name),
            if e["actual"] == "pass" {
                "passed"
            } else {
                "assertion failed"
            },
            printable(path),
            line,
            detail
        );
    }
    let target = if grade.baseline && !grade.failures.is_empty() {
        &e["before"]
    } else {
        &e["expected"]
    };
    format!(
        "{} · observed {} · expected {}{}",
        printable(name),
        compact(&e["actual"]),
        compact(target),
        if e["arguments_unchanged"] == false {
            " · input changed"
        } else {
            ""
        }
    )
}

impl Ui {
    pub fn new(json: bool, plain: bool) -> Self {
        Self {
            destination: Destination::Output(Sink::stdout()),
            json,
            color: !plain
                && !json
                && std::io::stdout().is_terminal()
                && std::env::var_os("NO_COLOR").is_none(),
            seq: 0,
            task: None,
            closed: false,
        }
    }
    pub fn connected(events: SyncSender<Value>, input: Receiver<Result<String>>) -> Self {
        Self {
            destination: Destination::Connected {
                events,
                session: Some(Session::from_client(input)),
            },
            json: true,
            color: false,
            seq: 0,
            task: None,
            closed: false,
        }
    }
    pub fn session(&mut self) -> Result<Session> {
        match &mut self.destination {
            Destination::Output(_) => Session::open(),
            Destination::Connected { session, .. } => session.take().ok_or_else(|| {
                Problem::blocked("A connected client can start only one coding task.")
            }),
        }
    }
    pub fn inline_patch(&self, len: usize) -> bool {
        !self.json
            || (matches!(self.destination, Destination::Connected { .. }) && len <= 12 * 1024)
    }
    pub fn bind(&mut self, id: &str) {
        self.task = Some(id.into());
    }
    pub fn style(&self, text: &str, c: &str) -> String {
        if self.color {
            format!("\x1b[{c}m{}\x1b[0m", printable(text))
        } else {
            printable(text)
        }
    }
    pub fn event(&mut self, event: &str, mut value: Value, text: &str) -> Result<()> {
        if self.closed {
            return Err(Problem::recovery(
                "Attempted to write past the end of the event stream.",
            ));
        }
        self.seq += 1;
        let terminal = event == "terminal";
        let encoded = if self.json {
            value["event"] = json!(event);
            value["schema"] = json!("bolt.event/1");
            value["seq"] = json!(self.seq);
            if let Some(id) = &self.task {
                value["task"] = json!(id);
            }
            serde_json::to_string(&value).unwrap()
        } else {
            text.to_owned()
        };
        if encoded.len() > 95 * 1024 {
            return Err(Problem::exhausted("Event exceeds its delivery allowance."));
        }
        match &self.destination {
            Destination::Connected { events, .. } => {
                events
                    .try_send(value)
                    .map_err(|_| Problem::partial("Client stalled or disconnected."))?;
            }
            Destination::Output(sink) => {
                if !encoded.is_empty() {
                    sink.write(&encoded, terminal || event == "plan");
                }
                if !sink.sync() {
                    return Err(Problem::partial("Output stream stalled or disconnected."));
                }
            }
        }
        self.closed = terminal;
        Ok(())
    }
    pub fn diff(&mut self, text: &str) -> Result<()> {
        if text.is_empty() {
            return Ok(());
        }
        let mut start = 0;
        while start < text.len() {
            let mut end = (start + 12 * 1024).min(text.len());
            if end < text.len() {
                if let Some(pos) = text.as_bytes()[start..end]
                    .iter()
                    .rposition(|&b| b == b'\n')
                {
                    end = start + pos + 1;
                } else {
                    while !text.is_char_boundary(end) {
                        end -= 1;
                    }
                }
            }
            let chunk = &text[start..end];
            let pretty = if self.json {
                String::new()
            } else {
                chunk
                    .lines()
                    .map(|l| {
                        self.style(
                            l,
                            match l.as_bytes().first() {
                                Some(b'+') => "32",
                                Some(b'-') => "31",
                                Some(b'@') => "36",
                                _ => "0",
                            },
                        )
                    })
                    .collect::<Vec<_>>()
                    .join("\n")
            };
            self.event(
                "patch",
                json!({"offset":start,"part":chunk,"more":end<text.len()}),
                &pretty,
            )?;
            start = end;
        }
        Ok(())
    }
    pub fn plan(&mut self, r: &Receipt, goal: &str, selection: &Value) -> Result<()> {
        let mut text = format!(
            "{}   {}   {}\n  Task      {}\n  Goal      {}\n  Model     {}\n  Exposure  {}\n  Billing   {}\n  Boundary  {}\n  Limits    {} s · {} MiB · {} decisions · {} edits",
            self.style("Bolt", "1;35"),
            self.style(&r.intent, "1"),
            short(&r.scope.revision),
            r.task,
            printable(goal),
            selection["account"].as_str().unwrap_or("none"),
            selection["exposure"].as_str().unwrap_or("none"),
            selection["billing"].as_str().unwrap_or("none"),
            selection["sandbox"].as_str().unwrap_or("none"),
            r.limits.seconds,
            r.limits.memory_mib,
            r.limits.max_model_calls,
            r.limits.max_changes
        );
        if let Some(origin) = &r.parent {
            text.push_str(&format!(
                "\n  From      {} · {} · fresh limits and checks · restore uses one edit",
                origin.task,
                short(&origin.revision)
            ));
        }
        for (path, entry) in &r.scope.entries {
            text.push_str(&format!(
                "\n  {:9} {path}",
                if !entry.manifest.present {
                    "Create"
                } else if entry.writable {
                    "Edit"
                } else {
                    "Read"
                }
            ));
        }
        if !r.scope.inventory.directories.is_empty() {
            text.push_str(&format!(
                "\n  Omitted   {} non-code or excluded entries from selected directories",
                r.scope.inventory.omitted
            ));
        }
        if let Some(f) = &r.frozen {
            let subject = match &f.plan {
                crate::contract::Contract::Function {
                    entry,
                    function,
                    cases,
                } => format!("{entry} · {function} · {} examples", cases.len()),
                crate::contract::Contract::Text { cases } => {
                    format!("{} literal counts · no code execution", cases.len())
                }
                crate::contract::Contract::Suite { entry } => {
                    format!("{entry} · one failing assertion · all tests required · no skips")
                }
            };
            text.push_str(&format!(
                "\n  Contract  {} · {}",
                short(&f.id),
                printable(&subject)
            ));
        } else if r.intent != "ask" {
            text.push_str("\n  Contract  none · the patch will need independent checks");
        }
        text.push_str("\n  Checkout  untouched · no host apply");
        self.event("plan", selection.clone(), &text)
    }
    pub fn progress(&mut self, op: &str, meta: Value, text: &str) -> Result<()> {
        self.event(
            "progress",
            json!({"operation":op,"data":meta}),
            &format!(
                "  {}  {}",
                self.style(&format!("{op:<10}"), "36"),
                printable(text)
            ),
        )
    }
    pub fn result(
        &mut self,
        r: &Receipt,
        feedback: Option<Value>,
        explain: bool,
    ) -> Result<Status> {
        let status = r.status;
        let mut msg = format!(
            "\n{}   {}\n  Task      {}",
            self.style(
                status.title(),
                match status {
                    Status::Verified | Status::Answered => "1;32",
                    Status::Failed | Status::Unresolved => "1;31",
                    _ => "1;33",
                }
            ),
            short(&r.revision),
            r.task
        );
        if let Some(origin) = &r.parent {
            msg.push_str(&format!(
                "\n  From      {} · previous {:.3} s and {} decisions counted separately",
                origin.task,
                origin.elapsed_us as f64 / 1e6,
                origin.decisions
            ));
        }
        if !r.answer.is_empty() {
            msg.push_str(&format!("\n\n{}\n", printable(&r.answer)));
        }
        for v in &r.refs {
            msg.push_str(&format!(
                "\n  Source    {} · line {} · {}",
                v["path"].as_str().unwrap_or(""),
                v["line"],
                short(&r.revision)
            ));
        }
        if let Ok(before) = r.grade(true) {
            msg.push_str(&format!("\n  Before    {}", witness(&before)));
        }
        if let Ok(after) = r.grade(false) {
            msg.push_str(&format!(
                "\n  Required  {} / {} passed · 0 skipped · {}",
                after.passed, after.total, after.check
            ));
            if !after.failures.is_empty() {
                msg.push_str(&format!("\n  Mismatch  {}", witness(&after)));
            }
        }
        if let Some(f) = &r.frozen {
            msg.push_str(&format!("\n  Scope     {}", f.plan.limitation()));
        }
        for p in &r.problems {
            msg.push_str(&format!(
                "\n  {}  {}",
                self.style("Reason  ", "33"),
                printable(&p.reason)
            ));
        }
        msg.push_str(&format!(
            "\n  Usage     {:.3} s · {} decision{} · {} edit{} · {} guest run{}",
            r.elapsed_us as f64 / 1e6,
            r.usage.decisions,
            if r.usage.decisions == 1 { "" } else { "s" },
            r.usage.edits,
            if r.usage.edits == 1 { "" } else { "s" },
            r.usage.guest_attempts,
            if r.usage.guest_attempts == 1 { "" } else { "s" }
        ));
        if r.provider != "none" {
            msg.push_str(if r.provider == "session" {
                "\n  Account   current client · usage unavailable to Bolt"
            } else {
                "\n  Account   Codex via ChatGPT · actual billing unknown"
            });
            if r.usage.reported_turns > 0 {
                msg.push_str(&format!(
                    " · {} input / {} output tokens",
                    r.usage.input_tokens, r.usage.output_tokens
                ));
            }
        }
        if !r.patch.is_empty() {
            msg.push_str(&format!("\n  Private   {} patch bytes · checkout untouched\n  Review    bh review {}\n  Revision  {}",r.patch.len(),r.task,r.revision));
        }
        if r.pending.is_some() && r.frozen.as_ref().is_some_and(|f| f.plan.vm()) {
            msg.push_str(&format!(
                "\n  Recovery  bh reconcile {} · guest inspection only",
                r.task
            ));
        }
        if let Some(ref v) = feedback {
            msg.push_str(&format!(
                "\n  Review    {} · {} ms reported",
                v["action"], v["review_ms"]
            ));
        }
        if explain {
            for span in &r.trace.spans {
                self.progress(
                    "timing",
                    json!(span),
                    &format!(
                        "{:>11} μs   {:16} {}",
                        span.duration(),
                        span.operation,
                        span.outcome
                    ),
                )?;
            }
        }
        let mut public = r.public();
        if let Some(v) = feedback {
            public["review"] = v;
        }
        self.event(
            "terminal",
            json!({"status":status,"exit":status.code(),"receipt":public}),
            &msg,
        )?;
        Ok(status)
    }
    pub fn answer(&mut self, text: &str, value: Value) -> Result<Status> {
        self.event(
            "terminal",
            json!({"status":"answered","exit":0,"result":value}),
            &printable(text),
        )?;
        Ok(Status::Answered)
    }
    pub fn fail(&mut self, p: &Problem) -> Status {
        let text = format!(
            "{}   {}",
            self.style(p.status.title(), "1;33"),
            printable(&p.reason)
        );
        let _ = self.event(
            "terminal",
            json!({"status":p.status,"exit":p.status.code(),"reason":p.reason}),
            &text,
        );
        p.status
    }
}
