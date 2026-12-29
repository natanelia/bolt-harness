use crate::common::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs, path::Path};

fn check_seal(out: &Path, paired: bool) {
    let mut hash = Sha256::new();
    let parts = if paired {
        vec![
            "bolt.export-with-undo/1",
            "base.json",
            "change.patch",
            "receipt.json",
            "candidate.json",
            "undo.patch",
            "undo.json",
        ]
    } else {
        vec![
            "bolt.undo-export/1",
            "candidate.json",
            "undo.patch",
            "undo.json",
        ]
    };
    for (i, name) in parts.iter().enumerate() {
        let bytes = if i == 0 {
            name.as_bytes().to_vec()
        } else {
            fs::read(out.join(name)).unwrap()
        };
        hash.update((bytes.len() as u64).to_le_bytes());
        hash.update(bytes);
    }
    assert_eq!(
        fs::read_to_string(out.join("COMPLETE")).unwrap(),
        hex::encode(hash.finalize())
    );
}

fn undo(repo: &Repo, task: &str, dir: &Path) -> Run {
    repo.run(&["undo", task, "--out", dir.to_str().unwrap()], &[])
}

fn bundle(repo: &Repo, run: &Run, dir: &Path) -> String {
    let forward = repo.run(
        &[
            "export",
            run.task(),
            "--out",
            dir.to_str().unwrap(),
            "--with-undo",
        ],
        &[],
    );
    forward.expect("answered", 0);
    assert_eq!(forward.last()["result"]["host_changes"], false);
    let proposal: Value =
        serde_json::from_slice(&fs::read(dir.join("undo.json")).unwrap()).unwrap();
    assert_eq!(proposal["matches_checkout"], false);
    assert_eq!(proposal["requires"], run.revision());
    assert_eq!(proposal["restores"], run.receipt()["base"]);
    assert_eq!(proposal["verified"], false);
    assert_eq!(proposal["checks_run"], 0);
    check_seal(dir, true);
    let text = fs::read_to_string(dir.join("undo.patch")).unwrap();
    assert_eq!(forward.last()["result"]["undo_bytes"], text.len());
    text
}

#[test]
fn commit_free_export_and_postimage_observation_cover_line_endings_and_no_newline() {
    for source in [
        SRC.to_owned(),
        SRC.replace('\n', "\r\n"),
        SRC.trim_end().to_owned(),
        format!("{SRC}{}// tail", "// π\n".repeat(100)),
    ] {
        let repo = Repo::new();
        repo.write("src/view.ts", &source);
        let run = repo.fix();
        run.expect("verified", 0);
        let pre = repo.outside("pair");
        let inverse = bundle(&repo, &run, &pre);
        assert!(inverse.contains("-export const label = \"Gray\";"));
        assert!(inverse.contains("+export const label = \"Grey\";"));
        assert_eq!(repo.source(), source);
        let copy = repo.outside("inverse");
        undo(&repo, run.task(), &copy).expect("stale", 5);
        assert!(!copy.exists());
        let post = source.replace("Grey", "Gray");
        // This is the test's independent installation. NymCode never writes here.
        repo.write("src/view.ts", &post);
        let now = undo(&repo, run.task(), &copy);
        now.expect("answered", 0);
        assert_eq!(now.last()["result"]["verified"], false);
        assert_eq!(now.last()["result"]["host_changes"], false);
        assert_eq!(repo.source(), post);
        assert_eq!(
            fs::read_to_string(copy.join("undo.patch")).unwrap(),
            inverse
        );
        let record: Value =
            serde_json::from_slice(&fs::read(copy.join("undo.json")).unwrap()).unwrap();
        assert_eq!(record["matches_checkout"], true);
        assert_eq!(record["restore_files"], json!(["src/view.ts"]));
        assert_eq!(record["remove_created_files"], json!([]));
        check_seal(&copy, false);
        undo(&repo, run.task(), &copy).expect("blocked", 2);
        undo(&repo, run.task(), &repo.work.join("inside")).expect("blocked", 2);
        assert!(!repo.work.join("inside").exists());
        repo.run(&["review", run.task()], &[]).expect("stale", 5);
    }
}

#[test]
fn external_hunks_are_read_in_reverse_at_exact_positions_and_require_every_neighbor() {
    let repo = Repo::new();
    let old = format!("{SRC}{}// tail", "// gap\n".repeat(80));
    repo.write("src/view.ts", &old);
    repo.write("src/other.ts", "export const neighbor = 8;\n");
    let selected = repo.outside("external.patch");
    fs::write(&selected,concat!(
        "--- a/src/view.ts\n+++ b/src/view.ts\n",
        "@@ -1 +1,2 @@\n-export const label = \"Grey\";\n+// changed\n+export const label = \"Gray\";\n",
        "@@ -83 +84 @@\n-// tail\n\\ No newline at end of file\n+// new tail\n\\ No newline at end of file\n")).unwrap();
    let run = repo.check(&selected, None);
    run.expect("verified", 0);
    let expected = bundle(&repo, &run, &repo.outside("pair"));
    let out = repo.outside("undo");
    let post = format!(
        "// changed\n{}",
        old.replace("Grey", "Gray")
            .replace("// tail", "// new tail")
    );
    repo.write("src/view.ts", post.replace("// gap", "// foreign"));
    undo(&repo, run.task(), &out).expect("stale", 5);
    repo.write("src/view.ts", &post);
    repo.write("src/other.ts", "export const neighbor = 9;\n");
    undo(&repo, run.task(), &out).expect("stale", 5);
    repo.write("src/other.ts", "export const neighbor = 8;\n");
    repo.write("src/extra.ts", "// added");
    undo(&repo, run.task(), &out).expect("stale", 5);
    assert!(!out.exists());
    fs::remove_file(repo.work.join("src/extra.ts")).unwrap();
    undo(&repo, run.task(), &out).expect("answered", 0);
    assert_eq!(
        fs::read_to_string(out.join("undo.patch")).unwrap(),
        expected
    );
    assert_eq!(repo.source(), post);
}

#[test]
fn created_files_can_be_proposed_for_removal_only_with_the_exact_approved_content() {
    for path in ["src/new.ts", "src/new.md"] {
        let repo = Repo::new();
        let text = "export const added = 123;\n";
        repo.write(
            "cases.json",
            json!({"kind":"text","cases":[
                {"name":"new symbol","path":path,"literal":"const added =","before":0,"after":1},
                {"name":"preserve","path":"src/view.ts","literal":"saved = 42","before":1,"after":1}
            ]})
            .to_string(),
        );
        let run = repo.run(
            &[FIX, &["--create", path]].concat(),
            &[inspect(path), change("r0", "s1", "", text)],
        );
        run.expect("verified", 0);
        let pre = repo.outside("pair");
        let inverse = bundle(&repo, &run, &pre);
        assert!(inverse.starts_with(&format!("--- a/{path}\n+++ /dev/null\n")));
        let removal = repo.outside("undo");
        assert!(!repo.work.join(path).exists());
        undo(&repo, run.task(), &removal).expect("stale", 5);
        repo.write(path, "newer content");
        undo(&repo, run.task(), &removal).expect("stale", 5);
        repo.write(path, text);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(repo.work.join(path), fs::Permissions::from_mode(0o755)).unwrap();
            undo(&repo, run.task(), &removal).expect("stale", 5);
            fs::set_permissions(repo.work.join(path), fs::Permissions::from_mode(0o644)).unwrap();
        }
        assert!(!removal.exists());
        undo(&repo, run.task(), &removal).expect("answered", 0);
        let info: Value =
            serde_json::from_slice(&fs::read(removal.join("undo.json")).unwrap()).unwrap();
        assert_eq!(info["remove_created_files"], json!([path]));
        assert_eq!(
            fs::read_to_string(removal.join("undo.patch")).unwrap(),
            inverse
        );
        assert_eq!(fs::read_to_string(repo.work.join(path)).unwrap(), text);
        assert_eq!(repo.source(), SRC);
        // An inert inverse never enables deletion in ordinary patch imports.
        repo.check(&removal.join("undo.patch"), None)
            .expect("blocked", 2);
    }
}

#[test]
fn changed_contract_or_unselected_work_cannot_authorize_an_inverse() {
    let repo = Repo::new();
    let fixed = repo.fix();
    let out = repo.outside("proposal");
    repo.write("src/view.ts", SRC.replace("Grey", "Gray"));
    repo.write("cases.json", "{}");
    undo(&repo, fixed.task(), &out).expect("stale", 5);
    assert!(!out.exists());
    let answer = repo.run(ASK, &[inspect("src/view.ts"), finish()]);
    answer.expect("answered", 0);
    undo(&repo, answer.task(), &out).expect("blocked", 2);
    assert!(!out.exists());
}

#[cfg(unix)]
#[test]
fn symlinks_hardlinks_and_equal_bytes_in_replaced_neighbors_are_refused() {
    use std::os::unix::fs::symlink;
    for attack in ["symlink", "hardlink", "replaced"] {
        let repo = Repo::new();
        repo.write("src/safe.ts", "// stable\n");
        let run = repo.fix();
        let dest = repo.outside("out");
        let post = SRC.replace("Grey", "Gray");
        repo.write("src/view.ts", &post);
        let current = repo.work.join("src/view.ts");
        match attack {
            "symlink" => {
                let target = repo.outside("other.ts");
                fs::rename(&current, &target).unwrap();
                symlink(&target, &current).unwrap();
            }
            "hardlink" => fs::hard_link(&current, repo.outside("other.ts")).unwrap(),
            _ => {
                fs::rename(repo.work.join("src/safe.ts"), repo.outside("prior.ts")).unwrap();
                repo.write("src/safe.ts", "// stable\n");
            }
        }
        undo(&repo, run.task(), &dest).expect("stale", 5);
        assert_eq!(repo.source(), post);
        assert!(!dest.exists());
    }
}

#[test]
fn repeated_first_line_round_trips_in_both_directions() {
    for (initial, replacement) in [("Grey", "Gray"), ("Gray", "Grey")] {
        let repo = Repo::new();
        let source = format!("{initial}\nGrey\nsaved = 42\n");
        let target = format!("{replacement}\nGrey\nsaved = 42\n");
        repo.write("src/view.ts", &source);
        let contract = |old, new| {
            repo.write("cases.json",json!({"kind":"text","cases":[
                {"name":"label","path":"src/view.ts","literal":"Gray","before":old,"after":new},
                {"name":"preserved","path":"src/view.ts","literal":"saved = 42","before":1,"after":1}
            ]}).to_string());
        };
        let was = u8::from(initial == "Gray");
        contract(was, 1 - was);
        let input = repo.outside("input.patch");
        let patch = format!(
            "--- a/src/view.ts\n+++ b/src/view.ts\n@@ -1,3 +1,3 @@\n-{initial}\n+{replacement}\n Grey\n saved = 42\n"
        );
        // An impossible offset in an external patch must still be rejected.
        fs::write(&input, patch.replace("+1,3", "+2,3")).unwrap();
        repo.check(&input, None).expect("stale", 5);
        fs::write(&input, patch).unwrap();
        let run = repo.check(&input, None);
        run.expect("verified", 0);
        let pair = repo.outside("pair");
        bundle(&repo, &run, &pair);
        assert_eq!(repo.source(), source);
        repo.check(&pair.join("change.patch"), Some(run.revision()))
            .expect("verified", 0);
        repo.write("src/view.ts", &target);
        let restored = repo.outside("after");
        undo(&repo, run.task(), &restored).expect("answered", 0);
        assert_eq!(
            fs::read(pair.join("undo.patch")).unwrap(),
            fs::read(restored.join("undo.patch")).unwrap()
        );
        contract(1 - was, was);
        repo.check(&pair.join("undo.patch"), None)
            .expect("verified", 0);
        assert_eq!(repo.source(), target);
    }
}
