use crate::common::*;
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
            &["read", "large.py", "--lines", "1"],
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
    for command in [
        &["search", "--context", "src", "label"][..],
        &["read", "src/view.ts"],
        &["files", "--context", "src"],
    ] {
        repo.run(&[command, &["--memory-mib", "31"]].concat(), &[])
            .expect("exhausted", 3);
    }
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

#[test]
fn distant_exact_lines_preserve_bytes_order_and_the_live_file_identity() {
    let repo = Repo::new();
    let mut text = String::from("☃ first\r\n");
    text.push_str(&" ".repeat(65_274 - text.len()));
    text.push_str("\nleft 👋\r\nright\n");
    text.push_str(&" ".repeat(132_000 - text.len()));
    text.push_str("\ntail");
    repo.write("src/big.ts", &text);
    let args = ["read", "src/big.ts", "--lines", "6,3-4,1"];
    let run = repo.run(&args, &[]);
    let result = page(&run);
    assert_eq!(result["files"], 1);
    assert_eq!(result["model_calls"], 0);
    assert!(result.get("page").is_none());
    let items = result["ranges"].as_array().unwrap();
    assert_eq!(items.len(), 3);
    for (entry, expected) in items
        .iter()
        .zip(["tail", "left 👋\r\nright\n", "☃ first\r\n"])
    {
        assert_eq!(entry["text"], expected);
        assert_eq!(entry["offset"], text.find(expected).unwrap());
        assert_eq!(
            entry["next_offset"],
            text.find(expected).unwrap() + expected.len()
        );
    }
    let bytes = items
        .iter()
        .map(|v| v["text"].as_str().unwrap().len())
        .sum::<usize>();
    let pinned = result["revision"].as_str().unwrap();
    let bounded = |size: usize| {
        let limit = size.to_string();
        let mut args = args.to_vec();
        args.extend(["--bytes", &limit, "--expected-revision", pinned]);
        repo.run(&args, &[])
    };
    assert_eq!(page(&bounded(bytes))["ranges"], result["ranges"]);
    let small = bounded(bytes - 1);
    small.expect("exhausted", 3);
    assert!(!small.text.contains("left 👋"));
    assert_eq!(
        page(&repo.run(&["read", "src/big.ts", "--line", "3"], &[]))["revision"],
        pinned
    );
    let missing = repo.run(&["read", "src/big.ts", "--lines", "1,7"], &[]);
    missing.expect("partial", 5);
    assert!(!missing.text.contains("first"));
    // A byte outside all requested ranges changes the full revision.
    let changed = text.replacen("      ", " extra", 1);
    repo.write("src/big.ts", &changed);
    let stale = bounded(bytes);
    stale.expect("stale", 5);
    assert!(!stale.text.contains("left 👋"));
    assert!(!repo.state.exists());
}

#[test]
fn source_names_have_a_separate_identity_and_require_no_source_content() {
    let repo = Repo::new();
    repo.write("src/pkg/b.ts", "throw new Error('untrusted')\n");
    repo.write("src/pkg/a.py", "do_not_print\n");
    repo.write(
        "src/pkg/special.ts",
        "Authorization: should_never_be_read\n",
    );
    repo.write("src/pkg/big.js", [0xff, 0x00]);
    repo.write("src/node_modules/ignored.ts", "unselected");
    repo.write("src/.hidden/ignored.ts", "unselected");
    repo.write("src/ignored.txt", "unselected");
    let list = |args: &[&str]| {
        let mut cmd = vec!["files", "--context", "src"];
        cmd.extend_from_slice(args);
        repo.run(&cmd, &[])
    };
    let first = list(&["--limit", "2"]);
    let r = page(&first);
    assert_eq!(r["schema"], "bolt.files/1");
    assert_eq!(r["files"], 5);
    assert_eq!(r["omitted"], 3);
    assert_eq!(r["source_bytes"], 0);
    assert_eq!(r["contents_checked"], false);
    assert_eq!(r["model_calls"], 0);
    assert_eq!(r["host_changes"], false);
    assert_eq!(
        r["paths"],
        serde_json::json!(["src/pkg/a.py", "src/pkg/b.ts"])
    );
    assert_eq!(r["more"], true);
    assert_eq!(r["next_offset"], 2);
    assert!(!first.text.contains("do_not_print"));
    let rev = r["revision"].as_str().unwrap();
    repo.write("src/pkg/a.py", "unrelated content with different size");
    let next = || list(&["--offset", "2", "--expected-revision", rev]);
    let rest = next();
    assert_eq!(
        page(&rest)["paths"],
        serde_json::json!(["src/pkg/big.js", "src/pkg/special.ts", "src/view.ts"])
    );
    assert_eq!(page(&rest)["more"], false);
    assert!(!rest.text.contains("should_never_be_read"));
    repo.run(&["read", "src/pkg/special.ts"], &[])
        .expect("blocked", 2);
    repo.run(&["read", "src/pkg/big.js"], &[])
        .expect("blocked", 2);
    let none = list(&["--glob", "missing*.py"]);
    assert_eq!(page(&none)["paths"], serde_json::json!([]));
    assert_eq!(page(&none)["files"], 0);
    let filter = list(&["--glob", "src/pkg/*.ts"]);
    assert_eq!(
        page(&filter)["paths"],
        serde_json::json!(["src/pkg/b.ts", "src/pkg/special.ts"])
    );
    list(&["--glob", "*.ts", "--expected-revision", rev]).expect("stale", 5);
    list(&["--offset", "6", "--expected-revision", rev]).expect("partial", 5);
    repo.write("src/pkg/something.py", "not disclosed");
    let stale = next();
    stale.expect("stale", 5);
    assert!(!stale.text.contains("something.py"));
    assert!(!repo.state.exists());
}

#[test]
fn membership_alone_is_not_a_pin_for_search_or_edit() {
    let repo = Repo::new();
    let names = repo.run(&["files", "--context", "src"], &[]);
    let id = page(&names)["revision"].as_str().unwrap();
    repo.run(
        &[
            "search",
            "--context",
            "src",
            "--expected-revision",
            id,
            "saved",
        ],
        &[],
    )
    .expect("stale", 5);
    let required = format!("src={id}");
    let denied = repo.run(
        &[
            "ask",
            "where?",
            "--context",
            "src",
            "--provider",
            "session",
            "--expect-tree",
            &required,
        ],
        &[],
    );
    denied.expect("stale", 5);
    assert!(!denied.events.iter().any(|e| e["event"] == "decision"));
    let matched = repo.run(&["search", "--context", "src", "saved"], &[]);
    let content = page(&matched)["revision"].as_str().unwrap();
    assert_ne!(content, id);
    repo.run(
        &["files", "--context", "src", "--expected-revision", content],
        &[],
    )
    .expect("stale", 5);
}

#[cfg(unix)]
#[test]
fn listing_checks_object_type_and_case_even_after_the_page_is_full() {
    for special in ["symlink", "alias", "hardlink", "mode"] {
        let repo = Repo::new();
        let source = repo.work.join("src/view.ts");
        let extra = repo.work.join("src/z.ts");
        match special {
            "symlink" => std::os::unix::fs::symlink(&source, &extra).unwrap(),
            "alias" => {
                if !repo.work.join("src/VIEW.ts").exists() {
                    repo.write("src/VIEW.ts", "alias");
                } else {
                    continue;
                }
            }
            "hardlink" => std::fs::hard_link(&source, &extra).unwrap(),
            "mode" => {
                use std::os::unix::fs::PermissionsExt;
                repo.write("src/z.ts", "extra");
                std::fs::set_permissions(&extra, std::fs::Permissions::from_mode(0o1700)).unwrap();
            }
            _ => unreachable!(),
        }
        let run = repo.run(&["files", "--limit", "1", "--context", "src"], &[]);
        run.expect("blocked", 2);
        assert!(run.last().get("result").is_none());
    }
}

#[test]
fn names_are_bounded_by_count_and_bytes_without_skipping_the_next_long_path() {
    let repo = Repo::new();
    for i in 0..260 {
        repo.write(&format!("src/small/item{i:03}.ts"), "");
    }
    let first = repo.run(&["files", "--context", "src/small", "--limit", "256"], &[]);
    let first = page(&first);
    assert_eq!(first["paths"].as_array().unwrap().len(), 256);
    assert_eq!(first["next_offset"], 256);
    assert_eq!(first["more"], true);
    assert_eq!(first["files"], 260);
    assert_eq!(first["path_bytes"], 256 * "src/small/item000.ts".len());

    let mut all = Vec::new();
    for i in 0..240 {
        let path = format!("src/long/path{i:03}{}.py", "p".repeat(124));
        repo.write(&path, "");
        all.push(path);
    }
    let short = "src/long/z.py";
    repo.write(short, "");
    all.push(short.to_owned());
    let one = repo.run(&["files", "--context", "src/long", "--limit", "256"], &[]);
    let one = page(&one);
    let count = 32768 / all[0].len();
    assert!(count < 240 && count * all[0].len() + short.len() <= 32768);
    assert_eq!(one["paths"], serde_json::json!(all[..count]));
    assert_eq!(one["path_bytes"], count * all[0].len());
    assert_eq!(one["next_offset"], count);
    assert_eq!(one["more"], true);
    let last = repo.run(
        &[
            "files",
            "--context",
            "src/long",
            "--offset",
            &count.to_string(),
            "--expected-revision",
            one["revision"].as_str().unwrap(),
        ],
        &[],
    );
    let last = page(&last);
    assert_eq!(last["paths"], serde_json::json!(all[count..]));
    assert_eq!(last["next_offset"], all.len());
    assert_eq!(last["more"], false);
    assert!(!repo.state.exists());
}

#[test]
fn nested_directory_order_survives_case_folding_and_different_name_lengths() {
    let repo = Repo::new();
    let expected = [
        "tree/B/two/j.py",
        "tree/B/two/zzzzz.ts",
        "tree/COM10.py",
        "tree/a/long.py",
        "tree/a/x.js",
        "tree/auxiliary.rs",
        "tree/c.py",
    ];
    for name in expected.iter().rev() {
        repo.write(name, "unique marker");
    }
    let list = repo.run(&["files", "--context", "tree"], &[]);
    assert_eq!(page(&list)["paths"], serde_json::json!(expected));
    let run = repo.run(&["search", "--context", "tree", "marker"], &[]);
    let hits = page(&run)["results"][0]["hits"].as_array().unwrap();
    assert_eq!(hits.len(), expected.len());
    for (hit, name) in hits.iter().zip(expected) {
        assert_eq!(hit["path"], name);
        assert_eq!(hit["byte"], 7);
    }
    // Case aliases can be far apart in the ordinary bytewise ordering.
    if !repo.work.join("tree/b").exists() {
        repo.write("tree/b/extra.py", "alias");
        repo.run(&["files", "--context", "tree"], &[])
            .expect("blocked", 2);
    }
}

#[cfg(unix)]
#[test]
fn case_insensitive_reserved_stems_and_sensitive_components_stay_excluded() {
    let repo = Repo::new();
    for path in [
        "a/PrN.py",
        "a/CoN .ts",
        "a/AuX.py",
        "a/nUl.rs",
        "a/CoM0.ts",
        "a/lPT9.py",
        "a/aCrEdEntIAlS.ts",
        "a/SEcreTs.py",
        "a/dir.Pem/b.rs",
    ] {
        repo.write(path, "must stay private");
        let run = repo.run(&["search", "--read", path, "private"], &[]);
        run.expect("blocked", 2);
        assert!(!run.text.contains("must stay private"));
    }
}

// Independently reproduce the old live format from the observed filesystem.
// Include the new single-file format without using the streaming implementation.
#[cfg(unix)]
fn live_ids(root: &std::path::Path, directory: bool, bytes: &[u8]) -> (String, String) {
    use sha2::{Digest, Sha256};
    use std::os::unix::fs::MetadataExt;
    let mut stream = Sha256::new();
    stream.update(b"bolt.live-scan/1");
    for (tag, name) in [(b'r', "."), (b'd', "src"), (b'f', "src/view.ts")] {
        if !directory && tag == b'd' {
            continue;
        }
        let meta = root.join(name).symlink_metadata().unwrap();
        stream.update([tag]);
        stream.update((name.len() as u64).to_le_bytes());
        stream.update(name.as_bytes());
        stream.update(meta.dev().to_le_bytes());
        stream.update(meta.ino().to_le_bytes());
        stream.update((meta.mode() & 0o7777).to_le_bytes());
    }
    stream.update((bytes.len() as u64).to_le_bytes());
    let mut fast = Sha256::new();
    fast.update(b"bolt.live-file/2");
    fast.update(stream.clone().finalize());
    fast.update(blake3::hash(bytes).as_bytes());
    fast.update(0u64.to_le_bytes());
    stream.update(bytes);
    stream.update(0u64.to_le_bytes());
    (hex::encode(stream.finalize()), hex::encode(fast.finalize()))
}

#[test]
#[cfg(unix)]
fn large_file_revision_also_honors_existing_read_and_search_pins() {
    let repo = Repo::new();
    let path = "src/view.ts";
    const MIB: usize = 1 << 20;
    for len in [MIB - 1, MIB, MIB + 1, MIB + 65_535] {
        let mut text = " ".repeat(len);
        text.replace_range(0..6, "MARKER");
        text.replace_range(65_533..65_537, "🚀");
        text.replace_range(len - 4..len, "TAIL");
        repo.write(path, &text);
        let (v1, v2) = live_ids(&repo.work, false, text.as_bytes());
        let (tree, _) = live_ids(&repo.work, true, text.as_bytes());
        let read = repo.run(&["read", path, "--bytes", "6"], &[]);
        let answer = page(&read);
        assert_eq!(answer["page"]["text"], "MARKER");
        let current = if len < MIB { &v1 } else { &v2 };
        assert_eq!(answer["revision"], *current);
        if len < MIB {
            assert!(answer.get("revision_scheme").is_none());
        } else {
            assert_eq!(answer["revision_scheme"], "bolt.live-file/2");
        }
        let selection = repo.run(&["search", "--context", "src", "TAIL"], &[]);
        assert_eq!(page(&selection)["revision"], tree);
        assert!(page(&selection).get("revision_scheme").is_none());

        let search = repo.run(
            &[
                "search",
                "--read",
                path,
                "TAIL",
                "--expected-revision",
                current,
            ],
            &[],
        );
        assert_eq!(page(&search)["revision"], *current);
        assert_eq!(page(&search)["results"][0]["hits"][0]["byte"], len - 4);
        if len >= MIB {
            let old = repo.run(
                &["search", "--read", path, "TAIL", "--expected-revision", &v1],
                &[],
            );
            assert_eq!(page(&old)["revision"], v1);
            assert_eq!(page(&old)["revision_scheme"], "bolt.live-scan/1");
            assert_eq!(page(&old)["results"], page(&search)["results"]);
        }
        text.replace_range(len - 4..len, "NEXT");
        repo.write(path, &text);
        for expected in [&v1, &v2, &tree] {
            let stale = repo.run(
                &[
                    "read",
                    path,
                    "--bytes",
                    "6",
                    "--expected-revision",
                    expected,
                ],
                &[],
            );
            stale.expect("stale", 5);
            assert!(!stale.text.contains("MARKER"));
        }
    }
    assert!(!repo.state.exists());
}

#[test]
fn large_file_rechecks_the_hidden_tail_before_disclosure() {
    let repo = Repo::new();
    let path = "src/view.ts";
    let prefix = "MUST_STAY_PRIVATE\n".to_owned() + &" ".repeat(1 << 20);
    repo.write(path, &prefix);
    let initial = repo.run(&["read", path, "--bytes", "32"], &[]);
    let id = page(&initial)["revision"].as_str().unwrap();
    let mut changed = prefix.into_bytes();
    *changed.last_mut().unwrap() = b'X';
    std::fs::write(repo.work.join(path), &changed).unwrap();
    let stale = repo.run(
        &["read", path, "--bytes", "32", "--expected-revision", id],
        &[],
    );
    stale.expect("stale", 5);
    assert!(!stale.text.contains("MUST_STAY_PRIVATE"));
    for tail in [b"\napi_key=fixture_only".as_slice(), b"\xff", b"\xf0\x9f"] {
        let mut bad = changed.clone();
        bad.extend_from_slice(tail);
        std::fs::write(repo.work.join(path), bad).unwrap();
        let blocked = repo.run(&["read", path, "--bytes", "32"], &[]);
        blocked.expect("blocked", 2);
        assert!(!blocked.text.contains("MUST_STAY_PRIVATE"));
    }
}

#[cfg(unix)]
#[test]
fn packed_siblings_keep_the_exact_directory_stream_across_multiple_listing_pages() {
    use sha2::{Digest, Sha256};
    use std::os::unix::fs::MetadataExt;
    let repo = Repo::new();
    let body = format!("keep\nmarker\n{}", " ".repeat(500));
    let mut files = Vec::new();
    for i in (0..513).rev() {
        let stem = if i % 3 == 0 { "Upper" } else { "lower" };
        let path = format!("many/{stem}_{i:04}{}.py", "a".repeat(i % 180));
        repo.write(&path, &body);
        files.push(path);
    }
    repo.write("many/skip.txt", "marker");
    files.sort_unstable();
    let mut stream = Sha256::new();
    stream.update(b"bolt.live-scan/1");
    for (tag, name) in [(b'r', "."), (b'd', "many")]
        .into_iter()
        .chain(files.iter().map(|name| (b'f', name.as_str())))
    {
        let meta = repo.work.join(name).symlink_metadata().unwrap();
        stream.update([tag]);
        stream.update((name.len() as u64).to_le_bytes());
        stream.update(name.as_bytes());
        stream.update(meta.dev().to_le_bytes());
        stream.update(meta.ino().to_le_bytes());
        stream.update((meta.mode() & 0o7777).to_le_bytes());
        if tag == b'f' {
            stream.update(512u64.to_le_bytes());
            stream.update(body.as_bytes());
        }
    }
    stream.update(1u64.to_le_bytes());
    let pin = hex::encode(stream.finalize());
    let run = repo.run(
        &[
            "search",
            "--context",
            "many",
            "--expected-revision",
            &pin,
            "marker",
            "miss",
        ],
        &[],
    );
    let answer = page(&run);
    assert_eq!(answer["revision"], pin);
    assert_eq!(answer["files"], files.len());
    assert_eq!(answer["omitted"], 1);
    assert_eq!(answer["results"][0]["matches"], files.len());
    assert_eq!(answer["results"][0]["hits"].as_array().unwrap().len(), 8);
    for (n, hit) in answer["results"][0]["hits"]
        .as_array()
        .unwrap()
        .iter()
        .enumerate()
    {
        assert_eq!(hit["path"], files[n]);
        assert_eq!(hit["line"], 2);
        assert_eq!(hit["byte"], 5);
    }
    assert_eq!(answer["results"][1]["matches"], 0);
    repo.write(files.last().unwrap(), "miss");
    repo.run(
        &[
            "search",
            "--context",
            "many",
            "--expected-revision",
            &pin,
            "marker",
        ],
        &[],
    )
    .expect("stale", 5);
}

#[cfg(unix)]
#[test]
fn checked_ancestors_cannot_exempt_a_sibling_from_path_rules() {
    let repo = Repo::new();
    for path in [
        format!("{}/{}.py", "a".repeat(200), "b".repeat(180)),
        format!("{}item.py", "dir/".repeat(15)),
    ] {
        repo.write(&path, "boundary");
    }
    let run = repo.run(&["search", "--context", ".", "boundary"], &[]);
    assert_eq!(page(&run)["results"][0]["matches"], 2);
    for path in [
        format!("{}/{}.py", "a".repeat(200), "b".repeat(181)),
        format!("{}item.py", "dir/".repeat(16)),
        "ok/a/COM1.py".to_owned(),
        "ok/credentials.ts".to_owned(),
        "ok/dir.pem/clean.ts".to_owned(),
        "ok/ghp_test.py".to_owned(),
        // The individual components are short. Their joined spelling is
        // a credential-like word and must still be screened as one path.
        "sk-example/another_long_word.py".to_owned(),
    ] {
        let repo = Repo::new();
        repo.write(&path, "never reveal");
        let run = repo.run(&["search", "--context", ".", "reveal"], &[]);
        run.expect("blocked", 2);
        assert!(!run.text.contains("never reveal"));
    }
}

#[test]
fn live_navigation_returns_locations_without_reusable_evidence() {
    let repo = Repo::new();
    for i in 0..20 {
        repo.write(&format!("misc{i:02}.py"), "αβ\ntag tag\n");
    }
    repo.write(".hidden.py", "tag");
    let lookup = |live: bool| {
        let mut args = vec![
            "search",
            "--context",
            ".",
            "--glob",
            "*.py",
            "tag",
            "absent",
        ];
        if live {
            args.push("--live");
        }
        repo.run(&args, &[])
    };
    let checked = lookup(false);
    let live = lookup(true);
    let verified = page(&checked);
    let result = page(&live);
    assert_eq!(result["schema"], "bolt.live-search/1");
    assert_eq!(result["view"], "live, single pass");
    assert_eq!(result["recheck_us"], 0);
    for key in ["revision", "comparison", "page", "cursor"] {
        assert!(result.get(key).is_none());
    }
    for key in [
        "files",
        "bytes",
        "omitted",
        "results",
        "globs",
        "host_changes",
        "model_calls",
    ] {
        assert_eq!(result[key], verified[key], "{key}");
    }
    assert_eq!(result["results"][0]["matches"], 40);
    assert_eq!(result["results"][0]["hits"][0]["byte"], 5);
    assert_eq!(result["results"][0]["hits"].as_array().unwrap().len(), 8);
    assert_eq!(result["results"][1]["matches"], 0);
    let bad = repo
        .command()
        .args([
            "search",
            "--context",
            ".",
            "--live",
            "--expected-revision",
            verified["revision"].as_str().unwrap(),
            "tag",
        ])
        .output()
        .unwrap();
    assert!(!bad.status.success());
    repo.run(&["search", "--live", "--context", "src", "tag"], &[])
        .expect("blocked", 2);
    assert!(!repo.state.exists());
}

#[test]
fn live_navigation_withholds_all_hits_on_a_late_screening_failure() {
    let repo = Repo::new();
    repo.write("a.py", "WORKSPACE_ONLY");
    repo.write("z.py", "Authorization: private\n");
    let run = repo.run(
        &["search", "--context", ".", "--live", "WORKSPACE_ONLY"],
        &[],
    );
    run.expect("blocked", 2);
    assert!(!run.text.contains("WORKSPACE_ONLY"));
    assert!(run.events[0].get("result").is_none());
}
