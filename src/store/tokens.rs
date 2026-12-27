//! Reconcile the reported portion of token use with actual provider attempts.
//! Missing cache or reasoning counters do not mean zero. Neither is additive.
use super::Usage;
use crate::{
    problem::{Problem, Result, valid_hex},
    runtime::{Metrics, Trace},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

/// Direct Responses may break cache writes down by minimum lifetime.
/// Preserve the provider counts without inferring a missing split or price.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WriteLifetimes {
    pub ttl_30m_tokens: u32,
    pub ttl_12h_tokens: u32,
}

impl WriteLifetimes {
    pub fn total(self) -> u64 {
        u64::from(self.ttl_30m_tokens) + u64::from(self.ttl_12h_tokens)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tokens {
    pub input: u64,
    pub output: u64,
    pub cached_input: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub written_input: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub write_lifetimes: Option<WriteLifetimes>,
    pub reasoning: Option<u64>,
}

impl Tokens {
    fn valid(self) -> bool {
        self.input <= u64::from(u32::MAX)
            && self.output <= u64::from(u32::MAX)
            && self
                .cached_input
                .unwrap_or(0)
                .checked_add(self.written_input.unwrap_or(0))
                .is_some_and(|n| n <= self.input)
            && self
                .write_lifetimes
                .is_none_or(|v| self.written_input == Some(v.total()))
            && self.reasoning.is_none_or(|r| r <= self.output)
    }
}

pub(super) fn provider(name: &str) -> bool {
    matches!(name, "chatgpt" | "bedrock" | "codex" | "local")
}

#[derive(Default)]
struct Counts {
    turns: u32,
    input: u64,
    output: u64,
    cached: u64,
    reasoning: u64,
    cache_reports: u32,
    cache_input: u64,
    cache_hits: u32,
    cache_write_reports: u32,
    lifetime_reports: u32,
    ttl_30m: u64,
    ttl_12h: u64,
    written: u64,
    reasoning_reports: u32,
}

impl Counts {
    fn add(&mut self, t: Tokens) -> bool {
        if !t.valid() || self.turns == u32::MAX {
            return false;
        }
        self.turns += 1;
        self.input += t.input;
        self.output += t.output;
        if let Some(c) = t.cached_input {
            self.cached += c;
            self.cache_reports += 1;
            self.cache_input += t.input;
            self.cache_hits += u32::from(c != 0);
        }
        if let Some(n) = t.written_input {
            self.written += n;
            self.cache_write_reports += 1;
        }
        if let Some(split) = t.write_lifetimes {
            self.lifetime_reports += 1;
            self.ttl_30m += u64::from(split.ttl_30m_tokens);
            self.ttl_12h += u64::from(split.ttl_12h_tokens);
        }
        if let Some(r) = t.reasoning {
            self.reasoning += r;
            self.reasoning_reports += 1;
        }
        true
    }
}

impl Usage {
    pub fn observe(&mut self, metrics: &mut Metrics, report: Tokens) -> Result<()> {
        if !report.valid() || metrics.tokens.is_some() || self.reported_turns == u32::MAX {
            return Err(Problem::recovery("Inconsistent provider token report."));
        }
        // Both report count and per-report tokens fit u32, so totals fit u64.
        metrics.tokens = Some(report);
        self.input_tokens += report.input;
        self.cached_input_tokens += report.cached_input.unwrap_or_default();
        self.output_tokens += report.output;
        self.reported_turns += 1;
        Ok(())
    }

    pub fn attempts(&self) -> u64 {
        [
            self.chatgpt_requests,
            self.local_requests,
            self.api_key_calls,
            self.codex_invocations,
        ]
        .into_iter()
        .map(u64::from)
        .sum()
    }

    /// Match each attempt to a durable intent in order during replay. Live
    /// checks already hold the sole writer and have no separate replay list.
    pub(super) fn reconciled(
        &self,
        trace: &Trace,
        route: &str,
        effects: Option<&[String]>,
    ) -> bool {
        let mut n = 0;
        let mut counts = Counts::default();
        for s in &trace.spans {
            if !provider(&s.operation) {
                if s.metrics.tokens.is_some() {
                    return false;
                }
                continue;
            }
            let Some(id) = s.metrics.effect_id.as_ref() else {
                return false;
            };
            if s.operation != route
                || !valid_hex(id, 32)
                || effects.is_some_and(|list| list.get(n) != Some(id))
                || s.metrics.decision.map(|d| d as usize) != Some(n + 1)
                || s.metrics.tokens.is_some_and(|t| {
                    (t.written_input.is_some() && !matches!(route, "bedrock" | "chatgpt"))
                        || (t.write_lifetimes.is_some() && route != "chatgpt")
                        || !counts.add(t)
                })
            {
                return false;
            }
            n += 1;
        }
        n as u64 == self.attempts()
            && effects.is_none_or(|list| list.len() == n)
            && counts.turns == self.reported_turns
            && counts.input == self.input_tokens
            && counts.output == self.output_tokens
            && counts.cached == self.cached_input_tokens
    }

    pub(super) fn project_tokens(&self, trace: &Trace, route: &str, public: &mut Value) {
        if route == "none" {
            return;
        }
        if self.reported_turns == 0 {
            public["input_tokens"] = Value::Null;
            public["output_tokens"] = Value::Null;
        }
        let mut counts = Counts::default();
        for t in trace.spans.iter().filter_map(|s| s.metrics.tokens) {
            if !counts.add(t) {
                break;
            }
        }
        // Old receipts can have aggregate totals without per-attempt detail.
        // Expose only fully supported breakdowns of the reported turns.
        let reports = self.reported_turns;
        let all = reports != 0 && reports == counts.turns;
        let cache = all && counts.cache_reports == reports;
        let reasoning = all && counts.reasoning_reports == reports;
        let complete = provider(route) && self.attempts() == u64::from(reports);
        public["cached_input_tokens"] = json!(cache.then_some(counts.cached));
        public["new_input_tokens"] = json!(cache.then(|| counts.input - counts.cached));
        if matches!(route, "bedrock" | "chatgpt") {
            let writes = all && counts.cache_write_reports == reports;
            public["cache_write_reports"] = json!(counts.cache_write_reports);
            public["cache_write_input_tokens"] = json!(writes.then_some(counts.written));
            public["ordinary_input_tokens"] =
                json!((cache && writes).then(|| counts.input - counts.cached - counts.written));
            if route == "chatgpt" {
                public["cache_lifetime_reports"] = json!(counts.lifetime_reports);
                public["cache_write_tokens_details"] =
                    if writes && counts.lifetime_reports == reports {
                        json!({"ttl_30m_tokens":counts.ttl_30m,"ttl_12h_tokens":counts.ttl_12h})
                    } else {
                        Value::Null
                    };
            }
        }
        public["reasoning_tokens"] = json!(reasoning.then_some(counts.reasoning));
        public["non_reasoning_output_tokens"] =
            json!(reasoning.then(|| counts.output - counts.reasoning));
        let attempts = self.attempts();
        // A missing counter isn't a miss. Compare quantities only on the
        // same observed subset. Positive reads don't prove eligibility.
        let covered = all && counts.cache_reports != 0;
        let ratio = |n: u64, d: u64| (d != 0).then(|| n as f64 / d as f64);
        public["cache"] = json!({
            "reporting_turns":counts.cache_reports,
            "coverage":if provider(route) {ratio(u64::from(counts.cache_reports),attempts)} else {None},
            "positive_reads":covered.then_some(counts.cache_hits),
            "observed_hit_rate":covered.then(||ratio(u64::from(counts.cache_hits),u64::from(counts.cache_reports))),
            "covered_input_tokens":covered.then_some(counts.cache_input),
            "covered_cached_tokens":covered.then_some(counts.cached),
            "observed_share":covered.then(||ratio(counts.cached,counts.cache_input)),
            "eligible_hit_rate":Value::Null
        });
        if matches!(route, "chatgpt" | "bedrock" | "local") {
            let (mut request, mut response, mut projection) = (0_u64, 0_u64, 0_u64);
            let mut bodies = 0;
            for span in &trace.spans {
                if span.operation == "context" {
                    projection = projection.saturating_add(span.metrics.bytes_out);
                } else if span.operation == route {
                    if span.metrics.bytes_in > 0 {
                        bodies += 1;
                    }
                    request = request.saturating_add(span.metrics.bytes_in);
                    response = response.saturating_add(span.metrics.bytes_out);
                }
            }
            public["transport"] = json!({
                "projection_bytes":(projection>0).then_some(projection),
                "request_body_bytes":(request>0).then_some(request),
                "request_bodies":bodies,
                "response_bytes_observed":(response>0).then_some(response),
                "scope":"serialized bodies on measured attempts, excludes headers and framing"
            });
        }
        public["token_coverage"] = json!({
            "attempts":provider(route).then(|| self.attempts()),"reported":reports,
            "complete":complete,"cache_reports":counts.cache_reports,
            "reasoning_reports":counts.reasoning_reports,
            "effective_cached_share": (complete && cache && counts.input != 0)
                .then(|| counts.cached as f64 / counts.input as f64),
            "eligible_hit_rate":Value::Null,
            "source":match route {"session"=>"client unobserved","local"=>"local peer","codex"=>"CLI",_=>"provider"},
            "scope":"reported turns only"
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::{Clock, Limits};
    use std::sync::{Arc, atomic::AtomicBool};

    const REPORT: Tokens = Tokens {
        input: 100,
        output: 30,
        cached_input: Some(75),
        written_input: None,
        write_lifetimes: None,
        reasoning: Some(12),
    };

    fn observe(reports: &[Option<Tokens>]) -> (Usage, Trace, Vec<String>) {
        let clock = Clock::new(Limits::new(60, 4096), Arc::new(AtomicBool::new(false)));
        let mut ledger = Usage::default();
        let mut trace = Trace::new();
        let mut ids = Vec::new();
        for (i, report) in reports.iter().enumerate() {
            let id = format!("{i:032x}");
            let mark = trace.start(&clock, "chatgpt", "revision");
            ledger.chatgpt_requests += 1;
            ledger.decisions += 1;
            let mut metrics = Metrics {
                effect_id: Some(id.clone()),
                decision: Some(ledger.decisions),
                ..Default::default()
            };
            if let Some(t) = report {
                ledger.observe(&mut metrics, *t).unwrap();
            }
            ids.push(id);
            trace.finish(&clock, "task", mark, metrics, None);
        }
        (ledger, trace, ids)
    }

    fn project(usage: &Usage, trace: &Trace) -> Value {
        let mut public = json!(usage);
        usage.project_tokens(trace, "chatgpt", &mut public);
        public
    }

    #[test]
    fn traffic_counts_measured_serializations_only() {
        let (u, mut t, _) = observe(&[Some(REPORT), None]);
        let v = project(&u, &t);
        assert!(v["transport"]["request_body_bytes"].is_null());
        assert_eq!(v["transport"]["request_bodies"], 0);
        t.spans[0].metrics.bytes_in = 1024;
        t.spans[0].metrics.bytes_out = 302;
        let v = project(&u, &t);
        assert_eq!(v["transport"]["request_bodies"], 1);
        assert_eq!(v["transport"]["request_body_bytes"], 1024);
        assert_eq!(v["transport"]["response_bytes_observed"], 302);
        assert!(v["transport"]["projection_bytes"].is_null());
    }

    #[test]
    fn long_chat_counts_survive_receipt_roundtrip_and_replay() {
        let (usage, trace, ids) = observe(&[Some(REPORT); 257]);
        let bytes = serde_json::to_vec(&(usage, trace)).unwrap();
        let (usage, mut trace): (Usage, Trace) = serde_json::from_slice(&bytes).unwrap();
        assert_eq!(usage.decisions, 257);
        assert_eq!(usage.reported_turns, 257);
        assert_eq!(trace.spans[255].metrics.decision, Some(256));
        assert!(usage.reconciled(&trace, "chatgpt", Some(&ids)));
        let view = project(&usage, &trace);
        assert_eq!(view["token_coverage"]["attempts"], 257);
        assert_eq!(view["token_coverage"]["reported"], 257);
        assert_eq!(view["token_coverage"]["complete"], true);
        assert_eq!(view["input_tokens"], 25_700);
        assert_eq!(view["cached_input_tokens"], 19_275);
        trace.spans[256].metrics.decision = Some(1);
        assert!(!usage.reconciled(&trace, "chatgpt", Some(&ids)));
    }

    #[test]
    fn replay_charges_reported_writes_once_and_withholds_incomplete_splits() {
        let split = WriteLifetimes {
            ttl_30m_tokens: 15,
            ttl_12h_tokens: 5,
        };
        let report = Tokens {
            written_input: Some(20),
            write_lifetimes: Some(split),
            ..REPORT
        };
        let (u, mut t, ids) = observe(&[Some(report), Some(report)]);
        assert!(u.reconciled(&t, "chatgpt", Some(&ids)));
        let v = project(&u, &t);
        assert_eq!(v["cache_write_input_tokens"], 40);
        assert_eq!(
            v["cache_write_tokens_details"],
            json!({"ttl_30m_tokens":30,"ttl_12h_tokens":10})
        );
        assert_eq!(v["new_input_tokens"], 50);
        assert_eq!(v["ordinary_input_tokens"], 10);
        assert_eq!(v["cache_lifetime_reports"], 2);
        t.spans[0].metrics.tokens.as_mut().unwrap().write_lifetimes = None;
        assert!(u.reconciled(&t, "chatgpt", Some(&ids)));
        let v = project(&u, &t);
        assert!(v["cache_write_tokens_details"].is_null());
        assert_eq!(v["cache_write_input_tokens"], 40);
        assert_eq!(v["cache_lifetime_reports"], 1);
        t.spans[0].metrics.tokens = Some(REPORT);
        assert!(u.reconciled(&t, "chatgpt", Some(&ids)));
        let v = project(&u, &t);
        assert_eq!(v["cache_write_reports"], 1);
        assert!(v["cache_write_input_tokens"].is_null());
        assert!(v["ordinary_input_tokens"].is_null());
        assert_eq!(v["new_input_tokens"], 50);
        for written in [None, Some(19), Some(26)] {
            t.spans[0].metrics.tokens = Some(Tokens {
                written_input: written,
                ..report
            });
            assert!(!u.reconciled(&t, "chatgpt", Some(&ids)));
        }
        t.spans[0].metrics.tokens = Some(report);
        for route in ["bedrock", "codex", "local"] {
            for span in &mut t.spans {
                span.operation = route.to_owned();
            }
            assert!(!u.reconciled(&t, route, Some(&ids)));
        }
    }

    #[test]
    fn final_representable_token_report_is_charged_once() {
        let max = u64::from(u32::MAX);
        let mut usage = Usage {
            reported_turns: u32::MAX - 1,
            input_tokens: max * (max - 1),
            ..Usage::default()
        };
        let mut m = Metrics::default();
        usage
            .observe(
                &mut m,
                Tokens {
                    input: max,
                    ..REPORT
                },
            )
            .unwrap();
        assert_eq!(usage.reported_turns, u32::MAX);
        assert_eq!(usage.input_tokens, max * max);
        let old = usage.clone();
        let mut next = Metrics::default();
        assert!(usage.observe(&mut next, REPORT).is_err());
        assert_eq!(usage, old);
        assert!(next.tokens.is_none());
    }

    #[test]
    fn a_cache_read_and_reasoning_are_subsets_of_existing_totals() {
        let (usage, trace, ids) = observe(&[
            Some(REPORT),
            Some(Tokens {
                input: 50,
                cached_input: Some(0),
                ..REPORT
            }),
        ]);
        assert!(usage.reconciled(&trace, "chatgpt", Some(&ids)));
        let view = project(&usage, &trace);
        assert_eq!(view["input_tokens"], 150);
        assert_eq!(view["new_input_tokens"], 75);
        assert_eq!(view["cached_input_tokens"], 75);
        assert_eq!(view["token_coverage"]["effective_cached_share"], 0.5);
        assert!(view["token_coverage"]["eligible_hit_rate"].is_null());
        assert_eq!(view["reasoning_tokens"], 24);
        assert_eq!(view["output_tokens"], 60);
        assert_eq!(view["non_reasoning_output_tokens"], 36);
        assert!(view["billed_microusd"].is_null());
    }

    #[test]
    fn cache_coverage_is_distinct_from_incidence_and_weighted_share() {
        let (u, t, _) = observe(&[
            Some(REPORT),
            Some(Tokens {
                input: 900,
                cached_input: Some(0),
                ..REPORT
            }),
            Some(Tokens {
                input: 300,
                cached_input: None,
                ..REPORT
            }),
            None,
        ]);
        let v = project(&u, &t);
        let c = &v["cache"];
        assert_eq!(c["reporting_turns"], 2);
        assert_eq!(c["coverage"], 0.5);
        assert_eq!(c["covered_input_tokens"], 1000);
        assert_eq!(c["covered_cached_tokens"], 75);
        assert_eq!(c["observed_share"], 0.075);
        assert_eq!(c["observed_hit_rate"], 0.5);
        assert_eq!(c["positive_reads"], 1);
        assert!(c["eligible_hit_rate"].is_null());
        assert!(v["cached_input_tokens"].is_null());
        for reports in [
            vec![None],
            vec![Some(Tokens {
                cached_input: None,
                ..REPORT
            })],
        ] {
            let (u, t, _) = observe(&reports);
            let v = project(&u, &t);
            assert_eq!(v["cache"]["coverage"], 0.0);
            assert!(v["cache"]["observed_hit_rate"].is_null());
            assert!(v["cache"]["observed_share"].is_null());
        }
    }

    #[test]
    fn absent_counters_incomplete_turns_and_zero_input_do_not_imply_zero_cache_use() {
        let (u, t, _) = observe(&[
            Some(REPORT),
            Some(Tokens {
                cached_input: None,
                reasoning: None,
                ..REPORT
            }),
        ]);
        let v = project(&u, &t);
        assert!(v["token_coverage"]["complete"] == true);
        assert_eq!(v["token_coverage"]["cache_reports"], 1);
        for key in [
            "cached_input_tokens",
            "reasoning_tokens",
            "new_input_tokens",
            "non_reasoning_output_tokens",
        ] {
            assert!(v[key].is_null(), "{key}");
        }
        let (u, t, ids) = observe(&[Some(REPORT), None]);
        assert!(u.reconciled(&t, "chatgpt", Some(&ids)));
        let v = project(&u, &t);
        assert_eq!(v["token_coverage"]["complete"], false);
        assert_eq!(v["token_coverage"]["attempts"], 2);
        assert_eq!(v["token_coverage"]["reported"], 1);
        assert_eq!(v["input_tokens"], 100);
        assert!(v["token_coverage"]["effective_cached_share"].is_null());
        let (u, t, _) = observe(&[Some(Tokens {
            input: 0,
            cached_input: Some(0),
            ..REPORT
        })]);
        let v = project(&u, &t);
        assert_eq!(v["cached_input_tokens"], 0);
        assert!(v["token_coverage"]["effective_cached_share"].is_null());
    }

    #[test]
    fn replay_rejects_wrong_routes_moved_reports_and_contradictions() {
        let (mut u, mut t, mut ids) = observe(&[Some(REPORT), Some(REPORT)]);
        assert!(!u.reconciled(&t, "local", Some(&ids)));
        ids.reverse();
        assert!(!u.reconciled(&t, "chatgpt", Some(&ids)));
        ids.reverse();
        assert!(u.reconciled(&t, "chatgpt", Some(&ids)));
        t.spans[1].metrics.decision = Some(1);
        assert!(!u.reconciled(&t, "chatgpt", Some(&ids)));
        t.spans[1].metrics.decision = Some(2);
        u.input_tokens -= 1;
        assert!(!u.reconciled(&t, "chatgpt", Some(&ids)));
        u.input_tokens += 1;
        t.spans[1].metrics.tokens = None;
        assert!(!u.reconciled(&t, "chatgpt", Some(&ids)));
        let mut m = Metrics::default();
        assert!(
            u.observe(
                &mut m,
                Tokens {
                    reasoning: Some(31),
                    ..REPORT
                }
            )
            .is_err()
        );
        assert!(
            u.observe(
                &mut m,
                Tokens {
                    cached_input: Some(101),
                    ..REPORT
                }
            )
            .is_err()
        );
        assert_eq!(u.reported_turns, 2);
        u.observe(&mut m, REPORT).unwrap();
        assert!(u.observe(&mut m, REPORT).is_err());
        assert_eq!(u.reported_turns, 3);
    }
}
