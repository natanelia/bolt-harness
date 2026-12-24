mod common;
use common::*;
use serde_json::{Value, json};
use std::fs;

const IMPORT: &[&str] = &[
    "recipe",
    "imports",
    "--old",
    "pkg.old",
    "--new",
    "pkg.next",
    "--scope",
    "src",
    "--contract",
    "migration.json",
];
const MAIN: &str = "# from pkg.old import No\nfrom pkg.old import A as Alias, B  # leave me\nmsg = 'pkg.old'\ndef use():\n    return Alias + B\n";
fn example() -> Repo {
    let r = Repo::new();
    r.write("src/main.py", MAIN);
    r.write(
        "src/second.py",
        "from pkg.old import C\r\nfrom pkg.old import D\r\n",
    );
    r.write(
        "src/generated.py",
        "# @generated\nfrom pkg.old import Nope\n",
    );
    r.write("src/test_entry.py", "from pkg.old import Static\n");
    r.write("migration.json",json!({"kind":"text","cases":[
        {"name":"redirect main","path":"src/main.py","literal":"from pkg.next import A as Alias","before":0,"after":1},
        {"name":"keep comment","path":"src/main.py","literal":"# from pkg.old import No","before":1,"after":1},
        {"name":"keep alias","path":"src/main.py","literal":"return Alias + B","before":1,"after":1},
        {"name":"redirect both","path":"src/second.py","literal":"from pkg.next import","before":0,"after":2}
    ]}).to_string());
    r
}
fn preview(r: &Repo) -> Value {
    let result = r.run(&[IMPORT, &["--diff"]].concat(), &[]);
    result.expect("answered", 0);
    assert!(result.text.contains("from pkg.next import A"));
    assert!(!r.state.exists());
    result.last()["result"].clone()
}
fn apply(r: &Repo, p: &Value) -> Run {
    r.run(
        &[IMPORT, &["--approve", p["approval"].as_str().unwrap()]].concat(),
        &[],
    )
}

#[test]
fn exact_import_set_and_externally_supplied_diff_receive_the_same_grade() {
    let r = example();
    let p = preview(&r);
    assert_eq!(p["sites"], 3);
    assert_eq!(p["files"], 2);
    assert_eq!(
        p["protected"],
        json!(["src/generated.py", "src/test_entry.py"])
    );
    assert_eq!(p["examples"][0]["line"], 2);
    assert_eq!(p["other_occurrences"], 2);
    let checked = apply(&r, &p);
    checked.expect("verified", 0);
    let receipt = checked.receipt();
    assert_eq!(receipt["recipe"]["approval"], p["approval"]);
    assert_eq!(receipt["candidate"], p["candidate"]);
    assert_eq!(receipt["usage"]["decisions"], 0);
    assert_eq!(receipt["usage"]["billed_microusd"], 0);
    assert_eq!(receipt["usage"]["edits"], 1);
    assert_eq!(receipt["usage"]["checks"], 2);
    r.run(&["review", checked.task()], &[])
        .expect("verified", 0);
    let out = r.outside("bundle");
    r.run(
        &["export", checked.task(), "--out", out.to_str().unwrap()],
        &[],
    )
    .expect("answered", 0);
    let patch = fs::read_to_string(out.join("change.patch")).unwrap();
    assert!(patch.contains("+from pkg.next import C\r\n"));
    assert!(!patch.contains("generated.py"));
    assert!(!patch.contains("test_entry.py"));
    let external = r.run(
        &[
            "check",
            "--scope",
            "src",
            "--contract",
            "migration.json",
            "--patch",
            out.join("change.patch").to_str().unwrap(),
            "--expected-revision",
            checked.revision(),
        ],
        &[],
    );
    external.expect("verified", 0);
    assert_eq!(external.receipt()["after"], receipt["after"]);
    assert_eq!(
        fs::read_to_string(r.work.join("src/main.py")).unwrap(),
        MAIN
    );
}

#[test]
fn guard_every_input_before_any_change_check_or_journal() {
    for which in [
        "scope",
        "protected",
        "candidate",
        "limits",
        "cases",
        "unexpected",
    ] {
        let r = example();
        let p = preview(&r);
        let mut args = IMPORT.to_vec();
        match which {
            "scope" => r.write("src/new.py", "x = 4"),
            "protected" => r.write("src/test_entry.py", "from pkg.old import Other\n"),
            "candidate" => r.write("src/main.py", format!("{MAIN}# tail\n")),
            "limits" => args.extend(["--timeout", "22"]),
            "cases" => r.write(
                "migration.json",
                fs::read_to_string(r.work.join("migration.json"))
                    .unwrap()
                    .replace("keep alias", "keep names"),
            ),
            _ => r.write("src/new.py", "from pkg.old import New\n"),
        }
        args.extend(["--approve", p["approval"].as_str().unwrap()]);
        let stale = r.run(&args, &[]);
        stale.expect("stale", 5);
        assert!(!r.state.exists());
        assert_eq!(stale.events.len(), 1);
    }
}

#[test]
fn competing_destination_and_unhandled_import_forms_block_every_site() {
    for source in [
        "from pkg.old import *\n",
        "from pkg.next import B\nfrom pkg.old import C\n",
        "    from pkg.old import X\n",
    ] {
        let r = example();
        r.write("src/extra.py", source);
        let p = r.run(IMPORT, &[]);
        p.expect("blocked", 2);
        assert!(p.last()["result"]["approval"].is_null());
        assert_eq!(p.last()["result"]["unsupported"][0]["path"], "src/extra.py");
        assert!(!r.state.exists());
    }
}

#[test]
fn explicit_contract_is_required_and_negative_control_cannot_be_overridden() {
    let r = example();
    r.run(&IMPORT[..IMPORT.len() - 2], &[]).expect("blocked", 2);
    let changed = fs::read_to_string(r.work.join("migration.json"))
        .unwrap()
        .replace(
            "from pkg.next import A as Alias",
            "from pkg.next import A as Other",
        );
    r.write("migration.json", changed);
    let p = preview(&r);
    let failed = apply(&r, &p);
    failed.expect("failed", 1);
    assert_eq!(failed.receipt()["usage"]["decisions"], 0);
    let out = r.outside("failed");
    r.run(
        &[
            "export",
            failed.task(),
            "--out",
            out.to_str().unwrap(),
            "--unverified",
        ],
        &[],
    )
    .expect("blocked", 2);
    assert!(!out.exists());
}

#[test]
fn esm_preserves_comments_aliases_type_only_and_untouched_declarations() {
    let r = Repo::new();
    let source = "import type {Theme as Colors} from '@app/old';\r\n// @app/old\r\nimport Root, {type ID, use as call} from \"@app/old\";\r\nexport const saved = 1;\r\n";
    r.write("src/components.ts", source);
    r.write(
        "src/module.js",
        "import '@app/old';\nconst copy = \"@app/old\";\n",
    );
    r.write("src/guards.d.ts", "import type {X} from '@app/old';\n");
    r.write("esm.json",json!({"kind":"text","cases":[
        {"name":"type and alias","path":"src/components.ts","literal":"@app/new","before":0,"after":2},
        {"name":"comments stay","path":"src/components.ts","literal":"// @app/old","before":1,"after":1},
        {"name":"literal stays","path":"src/module.js","literal":"@app/old","before":2,"after":1},
        {"name":"side effect","path":"src/module.js","literal":"import '@app/new';","before":0,"after":1},
        {"name":"declarations stay","path":"src/guards.d.ts","literal":"@app/old","before":1,"after":1}
    ]}).to_string());
    let args = &[
        "recipe",
        "imports",
        "--language",
        "esm",
        "--old",
        "@app/old",
        "--new",
        "@app/new",
        "--scope",
        "src",
        "--contract",
        "esm.json",
    ][..];
    let preview = r.run(args, &[]);
    preview.expect("answered", 0);
    let p = &preview.last()["result"];
    assert_eq!(p["sites"], 3);
    assert_eq!(p["files"], 2);
    assert_eq!(p["protected"], json!(["src/guards.d.ts"]));
    let done = r.run(
        &[args, &["--approve", p["approval"].as_str().unwrap()]].concat(),
        &[],
    );
    done.expect("verified", 0);
    assert_eq!(done.receipt()["usage"]["decisions"], 0);
    assert_eq!(done.receipt()["recipe"]["candidate"], done.revision());
    assert_eq!(
        fs::read_to_string(r.work.join("src/components.ts")).unwrap(),
        source
    );
    r.write("src/module.tsx", "import X from '@app/old';\n");
    r.run(args, &[]).expect("blocked", 2);
}
