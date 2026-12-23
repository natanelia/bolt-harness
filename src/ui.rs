//! Plain scrollback and versioned JSON Lines are projections of the same task.
use crate::{
    checker::{self, Evidence, show_links},
    edits::Route,
    problem::{Problem, Result, Status, short},
    receipt::{Receipt, Review},
    runtime::Span,
    source::{Answer, visible},
};
use serde_json::{Value, json};
use std::{
    fmt::Write as _,
    io::{self, IsTerminal},
};

pub struct Ui {
    json: bool,
    compact: bool,
    custom_state: bool,
    color: bool,
    seq: u32,
    task: Option<String>,
    sink: crate::sink::Sink,
}
pub fn millis(us: u64) -> String {
    if us >= 1_000_000 {
        format!("{:.2} s", us as f64 / 1e6)
    } else if us >= 1000 {
        format!("{:.2} ms", us as f64 / 1000.)
    } else {
        format!("{us} µs")
    }
}
fn route_name(route: Route) -> &'static str {
    match route {
        Route::Recipe => "guarded recipe",
        Route::Agent => "local fake agent",
        Route::External => "external diff",
    }
}

impl Ui {
    pub fn new(json: bool, compact: bool, custom_state: bool) -> Self {
        let color = !json
            && io::stdout().is_terminal()
            && std::env::var_os("NO_COLOR").is_none()
            && std::env::var("TERM").as_deref() != Ok("dumb");
        Self {
            json,
            compact,
            custom_state,
            color,
            seq: 0,
            task: None,
            sink: crate::sink::Sink::stdout(),
        }
    }
    fn styled(&self, s: &str, style: &str) -> String {
        if self.color {
            format!("\x1b[{style}m{s}\x1b[0m")
        } else {
            s.into()
        }
    }
    pub fn flush(&self) -> bool {
        self.sink.sync()
    }
    fn write(&mut self, text: &str) {
        self.sink.write(text, true);
    }
    fn event(&mut self, event: &str, mut value: Value) {
        self.seq += 1;
        value["schema"] = "bolt.event/1".into();
        value["event"] = event.into();
        value["seq"] = self.seq.into();
        if let Some(task) = &self.task {
            value["task"] = task.clone().into();
        }
        self.sink
            .write(&value.to_string(), matches!(event, "plan" | "terminal"))
    }
    pub fn plan(&mut self, r: &Receipt) -> Result<()> {
        self.task = Some(r.task.clone());
        if self.json {
            self.event("plan",json!({"account":"local, no credentials","exposure":"selected file to offline Linux guest only",
                "scope":checker::VERSION,"checks":checker::TOTAL,"base":r.base.manifest,"route":r.route,
                "profile":r.profile,"guest":r.runner,"limits":r.limits,"aggregate_memory_enforced":false,
                "host_publication":false}));
        } else {
            let heading = self.styled("Bolt 5.0   Stale links", "1");
            self.write(&format!("{heading}   ·   {}\n  {}   ·   {}   ·   {} cases\n  Local only   ·   offline Linux VM   ·   no account   ·   $0.00\n  {} s   ·   {} MiB admission budget   ·   256 MiB guest cap   ·   private patch",
                r.task,r.base.manifest.path,route_name(r.route),checker::TOTAL,r.limits.seconds,r.limits.memory_mib));
        }
        if !self.flush() {
            return Err(Problem::blocked("Could not deliver the execution plan."));
        }
        Ok(())
    }
    pub fn active(&mut self, op: &str, revision: &str) {
        if self.json {
            self.event("start", json!({"operation":op,"revision":revision}))
        } else if !self.compact {
            match op {
                "baseline" => self.write("\n  Reproducing the failure in a clean guest…"),
                "candidate" => self.write("  Testing the private patch in a second clean guest…"),
                _ => {}
            }
        }
    }
    pub fn guest_created(&mut self, phase: checker::Phase, effect: &str) {
        if self.json {
            self.event("guest_created", json!({"phase":phase,"effect":effect}))
        }
    }
    pub fn span(&mut self, span: &Span) {
        if self.json {
            self.event("span", json!({"span":span}))
        }
    }
    pub fn witness(&mut self, label: &str, e: &Evidence) {
        if self.json {
            self.event("observation",json!({"phase":e.phase,"revision":e.revision,"witness":e.rows.first(),"inventory":e.rows.len()}));
        } else if !self.compact
            && let Some(w) = e.rows.first()
        {
            self.write(&format!(
                "  {label:<10}AB AC BA   − B   →   {}",
                show_links(&w.output)
            ));
        }
    }
    pub fn error(&mut self, p: &Problem) {
        if self.json {
            self.event(
                "terminal",
                json!({"status":p.status,"exit":p.status.code(),"reason":p.reason}),
            )
        } else {
            self.write(&format!(
                "{}   {}",
                self.styled(p.status.title(), "1;33"),
                p.reason
            ))
        }
    }
    pub fn answer(&mut self, summary: &str, data: Value) {
        if self.json {
            self.event(
                "terminal",
                json!({"status":"answered","exit":0,"result":data}),
            )
        } else {
            self.write(summary)
        }
    }
    pub fn inspection(&mut self, path: &std::path::Path, count: usize) -> Result<()> {
        let path = path
            .to_str()
            .filter(|p| p.len() <= 1024 && !crate::source::is_sensitive(p))
            .map(|s| visible(s, 1024))
            .unwrap_or_else(|| "[withheld]".into());
        if self.json {
            self.event("plan",json!({"path":path,"queries":count,"account":"none","exposure":"local only","sandbox":"non-executing source reader","scope":"one file","max_bytes":crate::source::MAX_READ,"spend_ceiling_microusd":0}));
        } else if !self.compact {
            self.write(&format!(
                "  Inspect    {path}   ·   one file   ·   no execution or account   ·   $0.00"
            ));
        }
        if !self.flush() {
            return Err(Problem::blocked("Could not deliver the read plan."));
        }
        Ok(())
    }
    pub fn preview_plan(&mut self, req: &crate::preview::Request) -> Result<()> {
        let base = if req.base.is_some() {
            "working fixture"
        } else {
            "embedded fixture"
        };
        let change = if req.patch.is_some() {
            "selected diff"
        } else {
            "example diff"
        };
        if self.json {
            self.event("plan", json!({"account":"none","exposure":"local only",
                "sandbox":"non-executing predicate parser","scope":checker::VERSION,
                "base":base,"language":req.language,"change":change,"checks":0,
                "max_source_bytes":crate::edits::MAX_SOURCE,"max_patch_bytes":crate::edits::MAX_PATCH,
                "spend_ceiling_microusd":0,"host_publication":false}));
        } else {
            let title = self.styled("Bolt 5.0   Patch preview", "1");
            self.write(&format!("{title}   ·   {base}   ·   {change}\n  Read only   ·   no execution, model or account   ·   $0.00"));
        }
        if !self.flush() {
            return Err(Problem::blocked("Could not deliver the preview plan."));
        }
        Ok(())
    }
    pub fn preview(&mut self, result: &crate::preview::Preview) {
        if self.json {
            self.answer("", json!(result));
            return;
        }
        let links = |v: &[&str]| {
            if v.is_empty() {
                "∅".to_owned()
            } else {
                v.join(" ")
            }
        };
        let mut text = format!(
            "\n  {}   ·   {}   ·   static prediction\n  Remove B      AB AC BA   →   {}\n  Remove none   AB AC BA   →   {}\n",
            result.base.path,
            result.line_endings,
            links(&result.after_removing_b),
            links(&result.if_nothing_removed)
        );
        if !self.compact {
            text.push_str("\n  Link    Endpoint removed   Expected   Predicted\n");
            for row in &result.rows {
                let flag = if row.predicted == row.expected {
                    String::new()
                } else {
                    self.styled("  mismatch", "1;33")
                };
                let _ = writeln!(
                    text,
                    "  {:<7} {:<18} {:<10} {}{}",
                    row.edge, row.removed, row.expected, row.predicted, flag
                );
            }
        }
        let summary = match result.disagreements {
            0 => "The filter matches all four endpoint rules.".to_owned(),
            1 => "The filter disagrees with one endpoint rule.".to_owned(),
            n => format!("The filter disagrees with {n} endpoint rules."),
        };
        let _ = writeln!(text, "\n  {summary} No checks ran.");
        if !self.compact {
            text.push('\n');
            self.diff(&mut text, &result.patch);
        }
        let _ = writeln!(text, "\n  Candidate   {}", result.candidate.revision);
        let _ = writeln!(text, "  {}", result.scope);
        text.push_str("  Use bh check on the Linux runner for verification.");
        self.write(&text)
    }
    fn diff(&self, text: &mut String, patch: &str) {
        for line in patch.lines() {
            let style = if line.starts_with('+') {
                "32"
            } else if line.starts_with('-') {
                "31"
            } else if line.starts_with("@@") {
                "36"
            } else {
                "0"
            };
            let _ = writeln!(text, "  {}", self.styled(&visible(line, 2048), style));
        }
    }
    pub fn readout(&mut self, answer: &Answer) {
        let mut s = format!(
            "{}   {}",
            answer.manifest.path,
            short(&answer.manifest.revision)
        );
        for results in &answer.results {
            let _ = write!(
                s,
                "\n  Query {}   {} literal match{}",
                results.query_index + 1,
                results.matches,
                if results.matches == 1 { "" } else { "es" }
            );
            for hit in &results.hits {
                let _ = write!(s, "\n  {:>5}   {}", hit.line, hit.preview);
            }
            if results.truncated {
                let _ = write!(s, "\n  Showing the first {} matches.", results.hits.len());
            }
        }
        s.push_str("\n  Rechecked this working file only. No repository code ran.");
        let data = if answer.results.len() == 1 {
            let mut value = json!(answer.results[0]);
            value["manifest"] = json!(answer.manifest);
            value["scope"] = answer.scope.into();
            value
        } else {
            json!(answer)
        };
        self.answer(&s, data);
    }

    pub fn report(
        &mut self,
        r: &Receipt,
        review: Option<&Review>,
        show_diff: bool,
        explain: bool,
        elapsed: Option<u64>,
    ) {
        self.task = Some(r.task.clone());
        if self.json {
            let mut value = json!({"status":r.status,"exit":r.status.code(),"receipt":r.public(review),"delivery_us":elapsed});
            if show_diff {
                value["patch"] = r.candidate.as_ref().map(|c| c.patch.clone()).into();
            }
            self.event("terminal", value);
            return;
        }
        let style = match r.status {
            Status::Verified => "1;32",
            Status::Failed => "1;31",
            _ => "1;33",
        };
        let mut text = format!(
            "\n{}   ·   {}\n",
            self.styled(r.status.title(), style),
            checker::VERSION
        );
        if show_diff || self.compact {
            let _ = writeln!(text, "  Task       {}", r.task);
            for (label, e) in [("Before", r.before.as_ref()), ("After", r.after.as_ref())] {
                if let Some(w) = e.and_then(|e| e.rows.first()) {
                    let _ = writeln!(
                        text,
                        "  {label:<11}AB AC BA   − B   →   {}",
                        show_links(&w.output)
                    );
                }
            }
        }
        if let Some(after) = &r.after {
            if let Some(f) = &after.first_failure {
                let removed = if f.removed.is_empty() {
                    "nothing".to_owned()
                } else {
                    f.removed
                        .iter()
                        .map(|v| format!("{v:?}"))
                        .collect::<Vec<_>>()
                        .join(" ")
                };
                let _ = writeln!(
                    text,
                    "  Case {:<6}{}   − {}\n  Expected   {}   ·   observed {}\n  Rule       {}",
                    f.id,
                    show_links(&f.links),
                    removed,
                    show_links(&f.expected),
                    show_links(&f.actual),
                    f.criterion
                );
            }
            let previous = if after.previous_unchanged {
                "unchanged"
            } else {
                "changed"
            };
            if let Some(boundary) = after.rows.get(1) {
                let _ = writeln!(
                    text,
                    "  Boundary   remove nothing   →   {}   ·   previous map {previous}",
                    show_links(&boundary.output)
                );
            }
            let _ = writeln!(
                text,
                "  Required   {}/{} passed   ·   0 skipped   ·   typed outputs compared locally",
                after.passed,
                after.rows.len()
            );
        }
        if let Some(c) = &r.candidate {
            let _ = writeln!(
                text,
                "  Candidate  {}   ·   checkout untouched",
                short(&c.manifest.revision)
            );
            if show_diff {
                let _ = writeln!(text, "  Revision   {}\n", c.manifest.revision);
                self.diff(&mut text, &c.patch);
                text.push('\n');
            }
        }
        for reason in &r.problems {
            let _ = writeln!(text, "  Reason     {}", reason.reason);
        }
        if explain {
            let _ = writeln!(
                text,
                "  Scope      {} only   ·   {}",
                r.base.manifest.path,
                route_name(r.route)
            );
            let _ = writeln!(
                text,
                "  Checker    {}   ·   {}",
                short(&r.contract),
                checker::ORIGIN
            );
            let _ = writeln!(text, "  Guest      {}   ·   {}", r.profile, r.runner);
            let _ = writeln!(
                text,
                "\n  Operation             Elapsed      Gap        Outcome"
            );
            for s in &r.trace.spans {
                let _ = writeln!(
                    text,
                    "  {:<21} {:<12} {:<10} {}",
                    s.operation,
                    millis(s.duration()),
                    millis(s.decision_gap_us),
                    s.outcome
                );
                if let Some(q) = s.metrics.qemu_elapsed_us {
                    let _ = writeln!(
                        text,
                        "    QEMU {}   ·   in-guest driver {}   ·   {} bytes out",
                        millis(q),
                        millis(s.metrics.guest_driver_us.unwrap_or(0)),
                        s.metrics.bytes_out
                    );
                }
            }
            let mem = &r.trace.memory;
            let mib = |k: Option<u64>| {
                k.map(|x| format!("{:.1} MiB", x as f64 / 1024.))
                    .unwrap_or_else(|| "unavailable".into())
            };
            let _ = writeln!(
                text,
                "\n  Peaks      controller PSS sample {}   ·   QEMU RSS {}   ·   guest worker RSS {}",
                mib(mem.controller_pss_peak_sample_kib),
                mib(mem.qemu_peak_rss_kib),
                mib(mem.guest_worker_peak_rss_kib)
            );
            let _ = writeln!(text, "  Memory     {}", mem.notes);
            if let Some(span) = r.trace.longest() {
                let _ = writeln!(
                    text,
                    "  Longest    {} at {} on the sequential path",
                    span.operation,
                    millis(span.duration())
                );
            }
            if let Some(valid) = r.trace.first_valid_candidate_us {
                let _ = writeln!(
                    text,
                    "  Recorded   first eligible candidate after {}",
                    millis(valid)
                );
            }
            let _ = writeln!(
                text,
                "  Omitted    project-wide tests, type checking and host publication"
            );
        }
        let review = review
            .map(|v| format!("{:?} in {} ms (reported)", v.decision, v.review_ms))
            .unwrap_or_else(|| "pending".into());
        let _ = writeln!(
            text,
            "  Cost       $0.00   ·   {} fake model call{}   ·   {} elapsed   ·   human review {review}",
            r.usage.model_calls,
            if r.usage.model_calls == 1 { "" } else { "s" },
            millis(elapsed.unwrap_or(r.elapsed_us))
        );
        if !show_diff {
            let _ = write!(text, "\n  bh review {}", r.task);
        } else if !explain {
            let _ = write!(text, "\n  bh explain {}", r.task);
        }
        if r.status == Status::Verified {
            let _ = write!(
                text,
                "\n  bh export {} --out bolt-patch-{}",
                r.task,
                short(&r.task)
            );
        }
        if self.custom_state && (!explain || r.status == Status::Verified) {
            text.push_str("\n  Include the same --state directory with these commands.");
        }
        self.write(text.trim_end())
    }
}
