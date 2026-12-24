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
