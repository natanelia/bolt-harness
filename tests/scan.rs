mod common;
use common::*;
use serde_json::Value;

fn page(run: &Run) -> &Value {
    run.expect("answered", 0);
    &run.events.last().unwrap()["result"]
}

#[test]
fn directory_query_scales_beyond_an_edit_seal_and_does_not_create_history() {
    let repo = Repo::new();
    for i in 0..200 {
        repo.write(
            &format!("src/{i:03}/file.py"),
            format!("print('tag{i}')\n# marker\n{}", " ".repeat(2048)),
        );
    }
    repo.write("src/test_data.txt", "marker");
    repo.write("src/node_modules/ignored.ts", "marker");
    let call = || {
        repo.run(
            &["search", "--context", "src", "marker", "saved", "missing"],
            &[],
        )
    };
    let run = call();
    let v = page(&run);
    assert_eq!(v["files"], 201);
    assert_eq!(v["omitted"], 2);
    let results = &v["results"];
    assert_eq!(results[0]["matches"], 200);
    assert_eq!(results[0]["truncated"], true);
    assert_eq!(results[0]["hits"].as_array().unwrap().len(), 8);
    assert_eq!(results[0]["hits"][0]["path"], "src/000/file.py");
    assert_eq!(results[0]["hits"][0]["line"], 2);
    assert_eq!(results[1]["matches"], 1);
    assert_eq!(results[2]["matches"], 0);
    assert_eq!(v["revision"], page(&call())["revision"]);
    repo.write("src/new.ts", "missing\n");
    let changed = call();
    assert_ne!(v["revision"], page(&changed)["revision"]);
    assert_eq!(page(&changed)["results"][2]["matches"], 1);
    assert!(!repo.state.exists());
}

#[test]
fn boundary_matches_equal_a_clean_utf8_scan_and_offsets_can_page_a_long_line() {
    let repo = Repo::new();
    let mut data = "a".repeat(65_279);
    data.push_str("ababa\n");
    data.push_str(&" ".repeat(65_534 - data.len()));
    data.push_str("☃雨\n");
    data.push_str(&"a".repeat(180_000));
    data.push_str("\r\nend ☃");
    repo.write("large.py", &data);
    let queries = ["aba", "aaa", "☃", "雨", "end"];
    let run = repo.run(
        &[&["search", "--read", "large.py"][..], &queries].concat(),
        &[],
    );
    let result = page(&run);
    for (q, r) in queries.iter().zip(result["results"].as_array().unwrap()) {
        assert_eq!(data.matches(q).count(), r["matches"]);
        for ((byte, _), hit) in data
            .match_indices(q)
            .take(8)
            .zip(r["hits"].as_array().unwrap())
        {
            assert_eq!(hit["byte"], byte);
            assert_eq!(hit["line"], data[..byte].matches('\n').count() + 1);
        }
    }
    let run = repo.run(
        &["read", "large.py", "--offset", "65534", "--bytes", "5"],
        &[],
    );
    assert_eq!(page(&run)["page"]["text"], "☃");
    assert_eq!(page(&run)["page"]["next_offset"], 65_537);
    assert_eq!(result["revision"], page(&run)["revision"]);
    repo.run(&["read", "large.py", "--offset", "65535"], &[])
        .expect("blocked", 2);
    let end = repo.run(&["read", "large.py", "--line", "4"], &[]);
    assert_eq!(page(&end)["page"]["text"], "end ☃");
    assert_eq!(page(&end)["page"]["more"], false);
    repo.run(&["read", "large.py", "--line", "5"], &[])
        .expect("partial", 5);
}

#[test]
fn withholding_is_all_or_nothing_even_after_the_requested_page() {
    let repo = Repo::new();
    for marker in [
        "aUtHoRiZaTiOn: private",
        "aBcDeFgHIJKL1234567890xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        "sk-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "\u{202e}",
    ] {
        let mut data = "DO_NOT_RELEASE".to_owned();
        data.push_str(&" ".repeat(65_278 - data.len()));
        data.push_str(marker);
        repo.write("large.py", &data);
        for args in [
            &["search", "--read", "large.py", "DO_NOT_RELEASE"][..],
            &["read", "large.py", "--bytes", "100"],
        ] {
            let run = repo.run(args, &[]);
            run.expect("blocked", 2);
            assert_eq!(run.events.len(), 1);
            assert!(!run.text.contains("DO_NOT_RELEASE"));
        }
    }
    repo.write("large.py", "TAG\nsk-".to_string() + &"A".repeat(200_000));
    repo.run(&["read", "large.py"], &[]).expect("blocked", 2);
    repo.write("large.py", b"\xff");
    repo.run(&["read", "large.py"], &[]).expect("blocked", 2);
}

#[test]
fn scope_and_budget_controls_apply_to_large_read_mode_too() {
    let repo = Repo::new();
    repo.run(&["read", "../outside.py"], &[])
        .expect("blocked", 2);
    repo.run(&["search", "--context", "src", "--timeout", "0", "x"], &[])
        .expect("exhausted", 3);
    repo.run(&["search", "--read", "src/view.ts", "x", "x"], &[])
        .expect("blocked", 2);
    repo.write("src/nested/.git/HEAD", "nothing");
    repo.run(&["search", "--context", "src", "label"], &[])
        .expect("blocked", 2);
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink("src/view.ts", repo.work.join("link.ts")).unwrap();
        repo.run(&["read", "link.ts"], &[]).expect("blocked", 2);
        std::fs::hard_link(repo.work.join("src/view.ts"), repo.work.join("alias.ts")).unwrap();
        repo.run(&["read", "src/view.ts"], &[]).expect("blocked", 2);
    }
}

#[test]
fn multibyte_page_splits_preserve_offsets_and_withhold_incomplete_input() {
    let repo = Repo::new();
    for symbol in ["é", "録", "📦"] {
        for split in 1..symbol.len() {
            let start = 65536 - split;
            let body = format!(
                "{}{}alpha\n{}{}",
                " ".repeat(start),
                symbol,
                "文".repeat(23200),
                symbol
            );
            repo.write("text.py", &body);
            let result = repo.run(&["search", "--read", "text.py", symbol], &[]);
            let hits = &page(&result)["results"][0];
            assert_eq!(hits["matches"], 2);
            assert_eq!(hits["hits"][0]["byte"], start);
            assert_eq!(hits["hits"][0]["line"], 1);
            assert_eq!(hits["hits"][1]["byte"], body.len() - symbol.len());
            assert_eq!(hits["hits"][1]["line"], 2);
            let offset = start.to_string();
            let selected = repo.run(
                &["read", "text.py", "--offset", &offset, "--bytes", "4"],
                &[],
            );
            assert!(
                page(&selected)["page"]["text"]
                    .as_str()
                    .unwrap()
                    .starts_with(symbol)
            );

            let mut damaged = body.as_bytes().to_vec();
            damaged[..13].copy_from_slice(b"NEVER_PUBLISH");
            damaged[65536] = 0xff;
            repo.write("text.py", &damaged);
            let attempt = repo.run(&["read", "text.py"], &[]);
            attempt.expect("blocked", 2);
            assert_eq!(attempt.events.len(), 1);
            assert!(!attempt.text.contains("NEVER_PUBLISH"));
            repo.write("text.py", &damaged[..65536]);
            let cut = repo.run(&["search", "--read", "text.py", "NEVER_PUBLISH"], &[]);
            cut.expect("blocked", 2);
            assert!(!cut.text.contains("NEVER_PUBLISH"));
        }
    }
}

#[test]
fn continued_pages_bind_to_the_entire_live_file_and_its_identity() {
    let repo = Repo::new();
    let source = format!("ab中🔍first\nNEVER_RELEASE\n{}", " ".repeat(90_000));
    repo.write("page.py", &source);
    let first = repo.run(&["read", "page.py", "--bytes", "6"], &[]);
    let old = page(&first)["revision"].as_str().unwrap();
    assert_eq!(page(&first)["page"]["text"], "ab中");
    let next = page(&first)["page"]["next_offset"].to_string();
    let read = |version: &str| {
        repo.run(
            &[
                "read",
                "page.py",
                "--offset",
                &next,
                "--bytes",
                "32",
                "--expected-revision",
                version,
            ],
            &[],
        )
    };
    let search = || {
        repo.run(
            &[
                "search",
                "--read",
                "page.py",
                "first",
                "--expected-revision",
                old,
            ],
            &[],
        )
    };
    let second = read(old);
    assert!(
        page(&second)["page"]["text"]
            .as_str()
            .unwrap()
            .starts_with("🔍first")
    );
    assert_eq!(page(&search())["revision"], old);
    for bad in [&old[..12], &"g".repeat(64), &"A".repeat(64)] {
        read(bad).expect("blocked", 2);
    }
    // A changed byte outside both excerpts invalidates the selection.
    repo.write("page.py", format!("{}x", &source[..source.len() - 1]));
    for stale in [read(old), search()] {
        stale.expect("stale", 5);
        assert!(stale.last().get("result").is_none());
        assert!(!stale.text.contains("NEVER_RELEASE"));
    }
    // Keep the original inode allocated while installing identical bytes.
    std::fs::rename(repo.work.join("page.py"), repo.work.join("previous.py")).unwrap();
    repo.write("page.py", &source);
    read(old).expect("stale", 5);
    assert!(!repo.state.exists());
}

#[test]
fn repeated_search_binds_absence_to_directory_membership() {
    let repo = Repo::new();
    let first = repo.run(&["search", "--context", "src", "missing"], &[]);
    let old = page(&first)["revision"].as_str().unwrap();
    let again = || {
        repo.run(
            &[
                "search",
                "--context",
                "src",
                "saved",
                "missing",
                "--expected-revision",
                old,
            ],
            &[],
        )
    };
    assert_eq!(page(&again())["results"][1]["matches"], 0);
    repo.run(&["read", "src/view.ts", "--expected-revision", old], &[])
        .expect("stale", 5);
    repo.write("src/other.ts", "// missing NEVER_RELEASE\n");
    let stale = again();
    stale.expect("stale", 5);
    assert!(stale.last().get("result").is_none());
    assert!(!stale.text.contains("NEVER_RELEASE"));
    assert!(!repo.state.exists());
}

fn revision(run: &Run) -> String {
    page(run)["revision"].as_str().unwrap().to_owned()
}

#[test]
fn scanned_results_bind_to_a_sealed_task_and_replayed_receipt() {
    let repo = Repo::new();
    repo.write("src/sub/data.py", "print('keep')\n");
    repo.write("src/vendor/omitted.py", "not part of this search");
    repo.write("src/notes.txt", "not in scope");
    let file = revision(&repo.run(&["read", "src/view.ts"], &[]));
    let tree = revision(&repo.run(&["search", "--context", "src", "Grey", "other"], &[]));
    let file_arg = format!("src/view.ts={file}");
    let tree_arg = format!("src={tree}");
    let conditions = ["--expect-read", &file_arg, "--expect-tree", &tree_arg];
    let run = repo.run(
        &[FIX, &conditions].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
    );
    run.expect("verified", 0);
    let pins = &run.receipt()["matched_scans"];
    assert_eq!(pins[0]["revision"], file);
    assert_eq!(pins[0]["directory"], false);
    assert_eq!(pins[1]["revision"], tree);
    assert_eq!(pins[1]["directory"], true);
    assert_eq!(pins[1]["path"], "src");
    assert!(
        run.events
            .iter()
            .any(|e| e["event"] == "plan" && e["matched_scans"] == *pins)
    );
    let replay = repo.run(&["review", run.task()], &[]);
    replay.expect("verified", 0);
    assert_eq!(replay.receipt()["matched_scans"], *pins);
    let patch = repo.outside("saved.patch");
    std::fs::write(&patch, "--- a/src/view.ts\n+++ b/src/view.ts\n@@ -1,2 +1,2 @@\n-export const label = \"Grey\";\n+export const label = \"Gray\";\n export const saved = 42;\n").unwrap();
    let check = repo.run(
        &[
            &[
                "check",
                "--scope",
                "src",
                "--contract",
                "cases.json",
                "--patch",
                patch.to_str().unwrap(),
                "--expected-revision",
                run.revision(),
            ][..],
            &conditions,
        ]
        .concat(),
        &[],
    );
    check.expect("verified", 0);
    assert_eq!(check.receipt()["matched_scans"], *pins);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn stale_scans_stop_before_a_task_provider_or_project_execution() {
    let repo = Repo::new();
    let path = "src/view.ts";
    let file = revision(&repo.run(&["read", path], &[]));
    let tree = revision(&repo.run(&["search", "--context", "src", "Grey", "other"], &[]));
    let f = format!("{path}={file}");
    let d = format!("src={tree}");
    let stale = |args: &[&str]| {
        let result = repo.run(args, &[]);
        result.expect("stale", 5);
        assert_eq!(result.events.len(), 1);
        assert!(!repo.state.exists());
    };
    repo.write("src/new.py", "other = 1\n");
    stale(&[ASK, &["--expect-tree", &d]].concat());
    stale(&[
        "fix",
        "Stop on stale",
        "--scope",
        "src",
        "--test",
        "src/new.py",
        "--expect-tree",
        &d,
    ]);
    // The file itself is unchanged, but the earlier absence result no longer holds.
    stale(&[FIX, &["--expect-read", &f, "--expect-tree", &d]].concat());
    repo.write(path, SRC.replace("42", "43"));
    stale(&[FIX, &["--expect-read", &f]].concat());
    std::fs::rename(repo.work.join(path), repo.work.join("retired.ts")).unwrap();
    repo.write(path, SRC);
    stale(&[
        "run",
        "Do not call the service",
        "--file",
        path,
        "--expect-read",
        &f,
    ]);
}

#[test]
fn revisions_never_expand_authority_or_resolve_conflicting_guards() {
    let repo = Repo::new();
    let file = revision(&repo.run(&["read", "src/view.ts"], &[]));
    let f = format!("src/view.ts={file}");
    let outside = format!("../view.ts={file}");
    let dir = format!("sub={file}");
    let unselected = format!("other.py={file}");
    let blocked = |args: &[&str]| {
        let result = repo.run(&[FIX, args].concat(), &[]);
        result.expect("blocked", 2);
        assert_eq!(result.events.len(), 1);
        assert!(!repo.state.exists());
    };
    blocked(&["--expect-read", &outside]);
    blocked(&["--expect-tree", &dir]);
    blocked(&["--expect-read", &unselected]);
    blocked(&["--expect-read", &f, "--expect-read", &f]);
    blocked(&["--expect-read", "src/view.ts=1234"]);
    blocked(&["--expect-tree", "src"]);
    blocked(&["--expect-read", f.as_str()].repeat(9));
}

fn parallel_run(repo: &Repo, workers: &str, expected: Option<&str>) -> Run {
    let mut args = vec![
        "--no-history",
        "search",
        "--context",
        "src",
        "--workers",
        workers,
    ];
    if let Some(id) = expected {
        args.extend(["--expected-revision", id]);
    }
    args.extend(["tag", "東京", "pair", "irregular", "missing"]);
    repo.run(&args, &[])
}

#[test]
fn parallel_sibling_reads_preserve_a_serial_revision_and_hit_order() {
    let repo = Repo::new();
    for index in 0..92 {
        let body = match index % 9 {
            0 => String::new(),
            1 => format!("{}tag", " ".repeat(8189)),
            2 => format!("{}東京", " ".repeat(8187)),
            3 => format!("{}pair\ntag", " ".repeat(65_535)),
            4 => "irregular\n東京".into(),
            _ => "tag pair\r\ntag".into(),
        };
        repo.write(&format!("src/s{index:04}.py"), body);
    }
    repo.write("src/s0055-more/source.ts", "pair");
    repo.write("src/other.ignore", "missing");
    repo.write("src/s0018-dir/vendor/test.py", "missing");
    let normalize = |r: &Run| {
        let mut value = page(r).clone();
        for key in ["observed_us", "recheck_us", "queued_file_reads"] {
            value.as_object_mut().unwrap().remove(key);
        }
        value
    };
    let serial = parallel_run(&repo, "1", None);
    let expected = page(&serial)["revision"].as_str().unwrap();
    for count in ["2", "3", "4"] {
        let run = parallel_run(&repo, count, Some(expected));
        assert!(page(&run)["queued_file_reads"].as_u64().unwrap() > 120);
        assert_eq!(normalize(&serial), normalize(&run));
    }
    repo.write("src/new.ts", "unchanged query");
    let stale = parallel_run(&repo, "4", Some(expected));
    stale.expect("stale", 5);
    assert_eq!(stale.events.len(), 1);
    assert!(!stale.text.contains("irregular"));
    assert!(!repo.state.exists());
}

#[test]
fn worker_failures_never_expose_earlier_matches_or_hang() {
    let repo = Repo::new();
    for i in 0..70 {
        repo.write(&format!("src/q{i:03}.ts"), "tag PROTECTED_FIRST_HIT");
    }
    for (index, bad) in [
        (2, b"\xff".to_vec()),
        (18, b"Authorization: withheld".to_vec()),
        (60, format!("{}\u{202e}", " ".repeat(9000)).into_bytes()),
    ] {
        let path = format!("src/q{index:03}.ts");
        repo.write(&path, bad);
        let failed = parallel_run(&repo, "4", None);
        failed.expect("blocked", 2);
        assert_eq!(failed.events.len(), 1);
        assert!(!failed.text.contains("PROTECTED_FIRST_HIT"));
        repo.write(&path, "tag");
    }
    std::fs::hard_link(repo.work.join("src/q041.ts"), repo.work.join("other.ts")).unwrap();
    let denied = parallel_run(&repo, "4", None);
    denied.expect("blocked", 2);
    assert_eq!(denied.events.len(), 1);
    assert!(!denied.text.contains("PROTECTED_FIRST_HIT"));
    for workers in ["0", "5", "100"] {
        parallel_run(&repo, workers, None).expect("blocked", 2);
    }
    repo.run(
        &["search", "--workers", "2", "--read", "src/view.ts", "x"],
        &[],
    )
    .expect("blocked", 2);
}
