//! Small display snapshot from a finished task. Never copy the journal,
//! project text, model responses, file list or provider identity into a preference.
use crate::{
    problem::{Status, short},
    store::Receipt,
};

#[derive(Default, Clone, Copy)]
pub(super) struct Totals {
    pub requests: u64,
    pub reports: u64,
    pub input: u64,
    pub output: u64,
    pub cached: u64,
    pub cache_reports: u64,
    pub covered_input: u64,
    pub positive_reads: u64,
    pub reasoning: u64,
    pub reasoning_reports: u64,
}

impl Totals {
    pub fn add(&mut self, row: Self) {
        macro_rules! sum {($($f:ident),+) => { $(self.$f=self.$f.saturating_add(row.$f);)+ } }
        sum!(
            requests,
            reports,
            input,
            output,
            cached,
            cache_reports,
            covered_input,
            positive_reads,
            reasoning,
            reasoning_reports
        );
    }
    pub fn cache_share(&self) -> String {
        if self.covered_input == 0 {
            return "cache —".into();
        }
        // Never round a nearly complete prefix to 100%.
        let percent = u128::from(self.cached) * 100 / u128::from(self.covered_input);
        format!(
            "{percent}% cached{}",
            if self.cache_reports < self.requests {
                "*"
            } else {
                ""
            }
        )
    }
    pub fn tokens(&self, name: &str, count: u64, reports: u64) -> String {
        if reports == 0 {
            return format!("{name} —");
        }
        format!(
            "{}{} {name}",
            compact(count),
            if reports < self.requests { "+" } else { "" }
        )
    }
}

pub(super) fn compact(n: u64) -> String {
    match n {
        0..=9999 => n.to_string(),
        10000..=999999 => format!("{}.{:01}k", n / 1000, n % 1000 / 100),
        _ => format!("{}.{:01}M", n / 1000000, n % 1000000 / 100000),
    }
}

pub(crate) struct Summary {
    pub(super) totals: Totals,
    pub(super) last_input: Option<u64>,
    pub(super) elapsed: u64,
    pub(super) checks: u32,
    pub(super) edits: u32,
    pub(super) decisions: u32,
    pub(super) patch: usize,
    pub(super) rev: String,
    pub(super) cost: Option<u64>,
    pub(super) memory: Option<(&'static str, u64)>,
    pub(super) first_text: Option<u64>,
    pub(super) status: Status,
    pub(super) guest: bool,
}

impl Summary {
    pub(crate) fn capture(r: &Receipt) -> Self {
        let u = &r.usage;
        let mut totals = Totals {
            requests: u.attempts(),
            reports: u64::from(u.reported_turns),
            input: u.input_tokens,
            output: u.output_tokens,
            ..Totals::default()
        };
        let mut first_text = None;
        let mut last_input = None;
        for span in &r.trace.spans {
            if first_text.is_none() {
                first_text = span.metrics.first_text_us;
            }
            if matches!(
                span.operation.as_str(),
                "local" | "chatgpt" | "bedrock" | "codex"
            ) {
                last_input = span.metrics.tokens.map(|t| t.input);
            }
            if let Some(tokens) = span.metrics.tokens {
                if let Some(n) = tokens.cached_input {
                    totals.cache_reports += 1;
                    totals.cached += n;
                    totals.covered_input += tokens.input;
                    totals.positive_reads += u64::from(n > 0);
                }
                if let Some(n) = tokens.reasoning {
                    totals.reasoning_reports += 1;
                    totals.reasoning += n;
                }
            }
        }
        let m = &r.trace.memory;
        let memory = m
            .controller_pss_peak_sample_kib
            .map(|n| ("PSS", n))
            .or_else(|| {
                m.host_finish
                    .as_ref()?
                    .macos_footprint_bytes
                    .map(|n| ("footprint", n / 1024))
            })
            .or_else(|| {
                m.host_finish
                    .as_ref()?
                    .windows_working_set_bytes
                    .map(|n| ("working set", n / 1024))
            });
        Self {
            totals,
            last_input,
            elapsed: r.elapsed_us,
            checks: u.checks,
            edits: u.edits,
            decisions: u.decisions,
            patch: r.patch.len(),
            rev: short(&r.revision).to_owned(),
            cost: u.billed_microusd,
            memory,
            first_text,
            status: r.status,
            guest: r.frozen.as_ref().is_some_and(|f| f.plan.vm()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cache_share_uses_the_covered_input_and_never_rounds_up() {
        let mut t = Totals::default();
        assert_eq!(t.cache_share(), "cache —");
        t.add(Totals {
            covered_input: 1001,
            cached: 1000,
            cache_reports: 1,
            requests: 1,
            ..Default::default()
        });
        assert_eq!(t.cache_share(), "99% cached");
        t.add(Totals {
            input: 4000,
            requests: 1,
            ..Default::default()
        });
        assert_eq!(t.cache_share(), "99% cached*");
    }

    #[test]
    fn session_counts_missing_reports_and_inclusive_token_categories() {
        let mut t = Totals::default();
        assert_eq!(t.tokens("tokens", 0, 0), "tokens —");
        t.add(Totals {
            input: 1023,
            output: 19,
            reports: 1,
            requests: 1,
            cached: 1020,
            cache_reports: 1,
            ..Totals::default()
        });
        assert_eq!(
            t.tokens("tokens", t.input + t.output, t.reports),
            "1042 tokens"
        );
        t.add(Totals {
            requests: 1,
            ..Totals::default()
        });
        assert_eq!(
            t.tokens("tokens", t.input + t.output, t.reports),
            "1042+ tokens"
        );
        assert_eq!(
            t.tokens("reasoning", t.reasoning, t.reasoning_reports),
            "reasoning —"
        );
        assert_eq!(compact(99999), "99.9k");
    }
}
