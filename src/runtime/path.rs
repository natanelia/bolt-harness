//! Longest dependent work, with elapsed time measured independently. An
//! attached decision includes another process's idle and compute time. A
//! guest driver runs inside the guest interval, never add the two together.
use super::*;
use serde_json::{Value, json};

impl Trace {
    /// Capture the completed dependencies when work starts, before another
    /// independent operation can finish. The next join waits for all leaves.
    pub(super) fn frontier(&self) -> Vec<usize> {
        let n = self.spans.len();
        if n == 0 {
            return vec![];
        }
        let mut used = vec![false; n];
        for span in &self.spans {
            for &p in &span.parents {
                used[p - 1] = true;
            }
        }
        used.iter()
            .enumerate()
            .filter_map(|(i, u)| (!u).then_some(i + 1))
            .collect()
    }

    pub fn path(&self, elapsed: u64) -> Value {
        self.describe_path(elapsed, |_| {})
    }

    pub(super) fn describe_path(&self, elapsed: u64, selected: impl FnOnce(&[usize])) -> Value {
        if self
            .spans
            .first()
            .is_some_and(|span| self.validate(&span.task, elapsed).is_err())
        {
            return Value::Null;
        }
        let mut cost = vec![0u64];
        let mut via = vec![0usize];
        for span in &self.spans {
            let parent = span
                .parents
                .iter()
                .copied()
                .max_by_key(|&p| cost.get(p).copied().unwrap_or(0))
                .unwrap_or(0);
            // A public projection can be requested even for a stale receipt.
            if parent >= cost.len() || span.seq != cost.len() {
                return Value::Null;
            }
            via.push(parent);
            cost.push(cost[parent].saturating_add(span.duration()));
        }
        let mut node = (0..cost.len()).max_by_key(|&i| cost[i]).unwrap_or_default();
        let busy = cost[node];
        let mut path = vec![];
        let mut controller = 0;
        let mut model = 0;
        let mut attached = 0;
        let mut guest = 0;
        let mut packs = 0;
        let mut creates = 0;
        let mut engine_checks = None;
        let mut restart_checks = 0;
        let mut restarts = 0;
        let mut attached_guests = 0;
        let mut cleanup = 0;
        let mut samples = 0;
        let mut driver = 0u64;
        let mut qemu = 0u64;
        let mut failed = 0;
        let mut gaps = 0;
        let mut first_byte = 0u64;
        let mut observed_bytes = 0;
        let (mut headers, mut header_samples) = (0u64, 0usize);
        let (mut text, mut text_samples) = (0u64, 0usize);
        while node != 0 {
            path.push(node);
            let s = &self.spans[node - 1];
            let d = s.duration();
            if s.outcome != "complete" {
                failed += 1;
            }
            gaps += s.decision_gap_us;
            match s.operation.as_str() {
                "codex" | "chatgpt" | "bedrock" | "local" => {
                    model += d;
                    if let Some(at) = s.metrics.headers_us {
                        headers += at;
                        header_samples += 1;
                    }
                    if let Some(at) = s.metrics.first_text_us {
                        text += at;
                        text_samples += 1;
                    }
                    if s.metrics.response_clock.is_some()
                        && let Some(first) = s.metrics.first_byte_us
                    {
                        first_byte = first_byte.saturating_add(first);
                        observed_bytes += 1;
                    }
                }
                "session" => attached += d,
                "baseline" | "candidate" | "sandbox"
                    if s.metrics.qemu_elapsed_us.is_some() || s.metrics.effect_id.is_some() =>
                {
                    guest += d;
                    if let Some(g) = &s.metrics.guest {
                        samples += 1;
                        packs += g.pack_us;
                        if let Some(probes) = g.engine_check_us {
                            *engine_checks.get_or_insert(0u64) += probes;
                        }
                        creates += g.create_us.unwrap_or_default();
                        restart_checks += g.restart_check_us.unwrap_or_default();
                        restarts += usize::from(g.restarted && g.attach_us.is_some());
                        attached_guests += g.attach_us.unwrap_or_default();
                        cleanup += g.cleanup_us.unwrap_or_default();
                    }
                    driver = driver.saturating_add(s.metrics.guest_driver_us.unwrap_or_default());
                    qemu = qemu.saturating_add(s.metrics.qemu_elapsed_us.unwrap_or_default());
                }
                "isolation" | "launcher_open" => guest += d,
                "launcher_cleanup" => {
                    guest += d;
                    cleanup += d;
                }
                _ => controller += d,
            }
            node = via[node];
        }
        path.reverse();
        selected(&path);
        json!({"span_ids":path,"dependent_work_us":busy,"elapsed_us":elapsed,
            "outside_path_us":elapsed.saturating_sub(busy),"decision_gaps_us":gaps,
            "model_request_us":model,"client_wait_us":attached,"guest_stages_us":guest,
            "controller_us":controller,"failed_operations":failed,
            "included_in_model":{"observed_first_byte_us":(observed_bytes>0).then_some(first_byte),"samples":observed_bytes,
                "response_headers_us":(header_samples>0).then_some(headers),"header_samples":header_samples,
                "first_decoded_text_us":(text_samples>0).then_some(text),"text_samples":text_samples},
            "guest_host_intervals":(samples>0).then(||json!({"samples":samples,"pack_us":packs,"engine_check_us":engine_checks,"create_us":creates,"restarts":restarts,"restart_check_us":restart_checks,
                "attach_us":attached_guests,"cleanup_us":cleanup})),
            "included_in_guest":{"qemu_us":(qemu>0).then_some(qemu),"driver_us":(driver>0).then_some(driver)},
            "post_eligible_us":self.first_valid_candidate_us.map(|at|elapsed.saturating_sub(at))})
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn mark(op: &'static str, start: u64, parents: Vec<usize>) -> Mark {
        Mark {
            op,
            revision: "a".repeat(64),
            start,
            cpu: None,
            parents,
        }
    }
    #[test]
    fn container_costs_are_nested_and_malformed_totals_are_rejected() {
        let c = Clock::new(Limits::new(20, 2048), Arc::new(AtomicBool::new(false)));
        let mut trace = Trace::new();
        let m = Metrics {
            guest: Some(GuestIntervals {
                pack_us: 2,
                engine_check_us: Some(8),
                restarted: false,
                restart_check_us: None,
                create_us: Some(30),
                attach_us: Some(45),
                cleanup_us: Some(9),
            }),
            qemu_elapsed_us: Some(34),
            guest_driver_us: Some(20),
            ..Default::default()
        };
        trace.finish(&c, "id", mark("candidate", 0, vec![]), m, None);
        trace.spans[0].finish_us = 100;
        let path = trace.path(115);
        assert_eq!(path["guest_stages_us"], 100);
        assert_eq!(path["included_in_guest"]["qemu_us"], 34);
        assert_eq!(path["guest_host_intervals"]["engine_check_us"], 8);
        assert_eq!(path["guest_host_intervals"]["create_us"], 30);
        assert_eq!(path["guest_host_intervals"]["samples"], 1);
        assert_eq!(path["outside_path_us"], 15);
        for create in [Some(40), Some(100), Some(u64::MAX), None] {
            trace.spans[0].metrics.guest.as_mut().unwrap().create_us = create;
            assert!(trace.validate("id", 115).is_err());
        }
    }
    #[test]
    fn task_launcher_overhead_is_on_the_guest_path_once() {
        let c = Clock::new(Limits::new(20, 2048), Arc::new(AtomicBool::new(false)));
        let mut trace = Trace::new();
        for (op, start, end) in [
            ("launcher_open", 0, 5),
            ("baseline", 5, 25),
            ("session", 25, 30),
            ("launcher_cleanup", 30, 40),
        ] {
            let prior = trace.spans.len();
            let mut m = Metrics::default();
            if op == "baseline" {
                m.effect_id = Some("d".repeat(32));
                m.guest = Some(GuestIntervals {
                    create_us: Some(3),
                    attach_us: Some(12),
                    cleanup_us: Some(2),
                    ..Default::default()
                });
            }
            let parents = (prior > 0).then_some(prior).into_iter().collect();
            trace.finish(&c, "id", mark(op, start, parents), m, None);
            trace.spans.last_mut().unwrap().finish_us = end;
        }
        let path = trace.path(40);
        assert_eq!(path["guest_stages_us"], 35);
        assert_eq!(path["client_wait_us"], 5);
        assert_eq!(path["guest_host_intervals"]["cleanup_us"], 12);
        assert_eq!(path["guest_host_intervals"]["samples"], 1);
    }

    #[test]
    fn response_phases_are_nested_and_unknown_legacy_epochs_are_excluded() {
        let c = Clock::new(Limits::new(20, 2048), Arc::new(AtomicBool::new(false)));
        let mut trace = Trace::new();
        for (i, start) in [0, 100, 200].into_iter().enumerate() {
            let mut m = Metrics {
                first_byte_us: Some(250),
                ..Default::default()
            };
            if i < 2 {
                m.response_clock = Some(ResponseClock::HttpBody);
                m.headers_us = Some(10);
                m.first_byte_us = Some(30);
                m.first_text_us = Some(60);
            }
            let parents = if i == 0 { vec![] } else { vec![i] };
            trace.finish(&c, "id", mark("chatgpt", start, parents), m, None);
            trace.spans[i].finish_us = start + 100;
        }
        let results = &trace.path(300)["included_in_model"];
        assert_eq!(results["observed_first_byte_us"], 60);
        assert_eq!(results["samples"], 2);
        assert_eq!(results["response_headers_us"], 20);
        assert_eq!(results["first_decoded_text_us"], 120);
        for invalid in [Some(9), None, Some(61), Some(u64::MAX)] {
            trace.spans[0].metrics.first_byte_us = invalid;
            assert!(trace.validate("id", 300).is_err());
        }
    }
    #[test]
    fn parallel_branch_cost_is_not_added_to_its_sibling() {
        let c = Clock::new(Limits::new(20, 2048), Arc::new(AtomicBool::new(false)));
        let mut trace = Trace::new();
        let rows = [
            (mark("snapshot", 0, vec![]), 10),
            (mark("inspect", 10, vec![1]), 20),
            (mark("session", 10, vec![1]), 25),
            (mark("chatgpt", 28, vec![2, 3]), 40),
        ];
        for (m, end) in rows {
            trace.finish(&c, "id", m, Metrics::default(), None);
            trace.spans.last_mut().unwrap().finish_us = end;
            if trace.spans.len() == 3 {
                assert_eq!(trace.frontier(), vec![2, 3]);
            }
        }
        assert_eq!(trace.frontier(), vec![4]);
        trace.validate("id", 51).unwrap();
        let path = trace.path(51);
        assert_eq!(path["span_ids"], json!([1, 3, 4]));
        assert_eq!(path["dependent_work_us"], 37);
        assert_eq!(path["outside_path_us"], 14);
        assert_eq!(path["decision_gaps_us"], 3);
        assert_eq!(path["client_wait_us"], 15);
        assert_eq!(path["model_request_us"], 12);
        for parents in [
            vec![3, 2],
            vec![1, 3, 3],
            vec![4],
            vec![0],
            vec![5],
            vec![1],
        ] {
            let mut damaged = trace.clone();
            damaged.spans[3].parents = parents;
            assert!(damaged.validate("id", 51).is_err());
        }
    }
}
