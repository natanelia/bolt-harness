//! A diagnostic projection for review. Derive stage costs only from host
//! spans on the selected chain. Keep observed grades separate from whether
//! a task actually met every requirement or its evidence is still current.
use super::*;

#[derive(Serialize)]
pub(crate) struct CheckWork<'a> {
    pub dependent_us: u64,
    pub rejected_us: u64,
    pub attempts: Vec<Attempt<'a>>,
}

#[derive(Serialize)]
pub(crate) struct Attempt<'a> {
    pub revision: &'a str,
    pub baseline: bool,
    pub grade: &'static str,
    pub recorded: bool,
    pub dependent_us: u64,
    pub span_ids: Vec<usize>,
}

impl Trace {
    pub(crate) fn explain_path(
        &self,
        elapsed: u64,
        base: &str,
    ) -> (serde_json::Value, Option<CheckWork<'_>>) {
        let mut work = None;
        let summary = self.describe_path(elapsed, |chain| work = self.check_work(base, chain));
        (summary, work)
    }

    fn check_work<'a>(&'a self, base: &str, chain: &[usize]) -> Option<CheckWork<'a>> {
        // A task has one frozen contract and one recorded check per revision.
        // Guest files, their external grade and the journal write are distinct
        // host intervals. Nested VM times are already inside the check span.
        let mut attempts: Vec<Attempt<'a>> = Vec::new();
        for s in &self.spans {
            if !matches!(
                s.operation.as_str(),
                "baseline" | "candidate" | "structure" | "grade" | "record_check"
            ) {
                continue;
            }
            if !crate::problem::valid_hex(&s.revision, 64) {
                return None;
            }
            let n = match attempts.iter().position(|a| a.revision == s.revision) {
                Some(i) => i,
                None => {
                    attempts.push(Attempt {
                        revision: &s.revision,
                        baseline: s.revision == base,
                        grade: "unavailable",
                        recorded: false,
                        dependent_us: 0,
                        span_ids: Vec::new(),
                    });
                    attempts.len() - 1
                }
            };
            let a = &mut attempts[n];
            if a.recorded {
                return None;
            }
            match s.operation.as_str() {
                "grade" if s.outcome == "complete" => a.grade = "matched",
                "grade" if s.outcome == Status::Failed.title() => a.grade = "mismatch",
                "record_check" => a.recorded = s.outcome == "complete",
                _ => {}
            }
            if chain.binary_search(&s.seq).is_ok() {
                a.span_ids.push(s.seq);
                a.dependent_us = a.dependent_us.checked_add(s.duration())?;
            }
        }
        if attempts.is_empty() {
            return None;
        }
        Some(CheckWork {
            dependent_us: attempts.iter().map(|a| a.dependent_us).sum(),
            rejected_us: attempts
                .iter()
                .filter(|a| !a.baseline && a.recorded && a.grade == "mismatch")
                .map(|a| a.dependent_us)
                .sum(),
            attempts,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn check_costs_exclude_parallel_work_gaps_and_unrecorded_failures() {
        let mut t = Trace::new();
        let c = Clock::new(Limits::new(2, 2048), Arc::new(AtomicBool::new(false)));
        let base = "a".repeat(64);
        let failure = Problem::new(Status::Failed, "fixture");
        for (op, name, start, end, parents, problem) in [
            ("baseline", "a", 1, 6, vec![], None),
            ("inspect", "a", 0, 10, vec![], None),
            ("grade", "a", 10, 12, vec![1, 2], Some(&failure)),
            ("record_check", "a", 12, 13, vec![3], None),
            ("candidate", "b", 16, 22, vec![4], None),
            ("grade", "b", 22, 24, vec![5], Some(&failure)),
            ("record_check", "b", 24, 25, vec![6], None),
            ("candidate", "c", 26, 38, vec![7], None),
            ("grade", "c", 39, 40, vec![8], Some(&failure)),
        ] {
            let mark = Mark {
                op,
                revision: name.repeat(64),
                parents,
                start,
                cpu: None,
            };
            t.finish(&c, "t", mark, Metrics::default(), problem);
            t.spans.last_mut().unwrap().finish_us = end;
        }
        let (path, work) = t.explain_path(45, &base);
        assert_eq!(path, t.path(45));
        let work = work.unwrap();
        assert_eq!(work.attempts.len(), 3);
        assert_eq!(work.attempts[0].span_ids, [3, 4]);
        assert_eq!(work.attempts[1].span_ids, [5, 6, 7]);
        assert!(!work.attempts[2].recorded);
        assert_eq!(work.dependent_us, 3 + 9 + 13);
        assert_eq!(work.rejected_us, 9);
        assert!(t.explain_path(12, &base).1.is_none());
        assert!(Trace::new().explain_path(0, &base).1.is_none());
    }
}
