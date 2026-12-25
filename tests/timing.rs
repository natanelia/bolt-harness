mod common;
use common::*;

#[test]
fn path_preserves_an_unsuccessful_attempt_and_distinguishes_wait_from_compute() {
    let repo = Repo::new();
    let job = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            change("r1", "s2", "Blue", "Gray"),
        ],
    );
    job.expect("verified", 0);
    let report = repo.run(&["explain", job.task()], &[]);
    report.expect("verified", 0);
    let mem = &report.receipt()["memory"];
    assert!(mem["host_start"].is_object() && mem["host_finish"].is_object());
    assert_eq!(mem["aggregate_enforced"], false);
    assert!(mem["workload_cgroup_peak_kib"].is_null());
    #[cfg(target_os = "linux")]
    if std::path::Path::new("/sys/fs/cgroup/memory.current").exists()
        && std::fs::read_to_string("/proc/self/cgroup").is_ok_and(|s| s.trim() == "0::/")
    {
        assert!(mem["host_finish"]["cgroup_v2"]["current_bytes"].is_number());
    }
    let path = &report.receipt()["critical_path"];
    let us = |key: &str| path[key].as_u64().unwrap();
    assert_eq!(us("failed_operations"), 1);
    assert_eq!(us("model_request_us"), 0);
    assert_eq!(us("guest_stages_us"), 0);
    assert_eq!(
        us("dependent_work_us"),
        us("client_wait_us") + us("controller_us")
    );
    assert_eq!(
        us("dependent_work_us") + us("outside_path_us"),
        us("elapsed_us")
    );
    assert_eq!(path["elapsed_us"], report.receipt()["elapsed_us"]);
    let spans: Vec<_> = report
        .events
        .iter()
        .filter(|ev| ev["operation"] == "timing")
        .map(|ev| &ev["data"])
        .collect();
    let work = &report
        .events
        .iter()
        .find(|e| e["operation"] == "check_work")
        .unwrap()["data"];
    let attempts = work["attempts"].as_array().unwrap();
    assert_eq!(attempts.len(), 3);
    assert_eq!(attempts[0]["revision"], job.receipt()["base"]);
    assert_eq!(attempts[2]["revision"], job.receipt()["candidate"]);
    let mut total = 0;
    for (i, a) in attempts.iter().enumerate() {
        let checks = spans.iter().filter(|s| {
            s["revision"] == a["revision"]
                && matches!(
                    s["operation"].as_str(),
                    Some("grade" | "structure" | "baseline" | "candidate" | "record_check")
                )
        });
        let mut ids = Vec::new();
        let mut time = 0;
        for s in checks {
            ids.push(s["seq"].clone());
            time += s["finish_us"].as_u64().unwrap() - s["start_us"].as_u64().unwrap();
        }
        assert_eq!(a["span_ids"].as_array().unwrap(), &ids);
        assert_eq!(a["dependent_us"], time);
        assert_eq!(a["recorded"], true);
        assert_eq!(a["baseline"], i == 0);
        assert_eq!(a["grade"], if i == 1 { "mismatch" } else { "matched" });
        total += time;
    }
    assert_eq!(work["dependent_us"], total);
    assert_eq!(work["rejected_us"], attempts[1]["dependent_us"]);
    assert!(total <= us("dependent_work_us"));
    assert!(job.events.iter().all(|ev| ev["operation"] != "check_work"));
    let mut seen = 0;
    for (i, span) in spans.iter().enumerate() {
        assert_eq!(span["seq"], i + 1);
        assert_eq!(span["task"], job.task());
        if span["operation"] == "session" {
            seen += 1;
            assert_eq!(span["metrics"]["decision"], seen);
            assert!(span["metrics"]["first_byte_us"].is_null());
            assert!(span["charge_microusd"].is_null());
        }
        for p in span["parents"].as_array().unwrap() {
            let parent = &spans[p.as_u64().unwrap() as usize - 1];
            assert!(span["start_us"].as_u64().unwrap() >= parent["finish_us"].as_u64().unwrap());
        }
    }
    assert_eq!(seen, 3);
    assert_eq!(path["span_ids"].as_array().unwrap().len(), spans.len());
}
