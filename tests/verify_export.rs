mod common;
use common::*;
use sha2::{Digest, Sha256};
use std::{fs, path::Path};

fn verify(repo: &Repo, id: &str, dir: &Path, seal: Option<&str>) -> Run {
    let mut args = vec!["verify-export", id, "--dir", dir.to_str().unwrap()];
    if let Some(hash) = seal {
        args.extend(["--expected-seal", hash]);
    }
    repo.run(&args, &[])
}

fn substitute(dir: &Path, label: &str, data: &[u8]) {
    fs::write(dir.join(label), data).unwrap();
    // Build an internally consistent replacement, independent of Bolt.
    let mut hash = Sha256::new();
    let tag = b"bolt.export-with-undo/1";
    hash.update((tag.len() as u64).to_le_bytes());
    hash.update(tag);
    for name in [
        "base.json",
        "change.patch",
        "receipt.json",
        "candidate.json",
        "undo.patch",
        "undo.json",
    ] {
        let bytes = fs::read(dir.join(name)).unwrap();
        hash.update((bytes.len() as u64).to_le_bytes());
        hash.update(bytes);
    }
    fs::write(dir.join("COMPLETE"), hex::encode(hash.finalize())).unwrap();
}

#[test]
fn all_package_kinds_reconstruct_from_private_history_and_exact_working_inputs() {
    let repo = Repo::new();
    let task = repo.fix();
    for pair in [false, true] {
        let dir = repo.outside(if pair { "both" } else { "one" });
        let mut args = vec!["export", task.task(), "--out", dir.to_str().unwrap()];
        if pair {
            args.push("--with-undo");
        }
        let run = repo.run(&args, &[]);
        run.expect("answered", 0);
        let seal = fs::read_to_string(dir.join("COMPLETE")).unwrap();
        assert_eq!(run.last()["result"]["seal"], seal);
        let checked = verify(&repo, task.task(), &dir, Some(&seal));
        checked.expect("answered", 0);
        let result = &checked.last()["result"];
        assert_eq!(result["matches_receipt"], true);
        assert_eq!(result["matches_checkout"], "base");
        assert_eq!(result["contract_status"], "verified");
        assert_eq!(result["verified"], false);
        assert_eq!(result["checks_run"], 0);
        assert_eq!(result["domain"], run.last()["result"]["domain"]);
        verify(&repo, task.task(), &dir, Some(&"1".repeat(64))).expect("blocked", 2);
        verify(&repo, repo.fix().task(), &dir, None).expect("blocked", 2);
    }
    repo.write("src/view.ts", SRC.replace("Grey", "Gray"));
    verify(&repo, task.task(), &repo.outside("both"), None).expect("stale", 5);
    let dir = repo.outside("inverse");
    let proposed = repo.run(&["undo", task.task(), "--out", dir.to_str().unwrap()], &[]);
    proposed.expect("answered", 0);
    let check = verify(&repo, task.task(), &dir, None);
    check.expect("answered", 0);
    assert_eq!(
        check.last()["result"]["seal"],
        proposed.last()["result"]["seal"]
    );
    assert_eq!(check.last()["result"]["matches_checkout"], "candidate");
    repo.write("src/view.ts", "someone edited this again\n");
    verify(&repo, task.task(), &dir, None).expect("stale", 5);
}

#[test]
fn an_internally_consistent_replacement_is_still_not_the_original_receipt() {
    let repo = Repo::new();
    let task = repo.fix();
    let dir = repo.outside("pair");
    repo.run(
        &["apply", task.task(), "--export-only", dir.to_str().unwrap()],
        &[],
    )
    .expect("answered", 0);
    let original = fs::read(dir.join("COMPLETE")).unwrap();
    for file in [
        "base.json",
        "change.patch",
        "receipt.json",
        "candidate.json",
        "undo.patch",
        "undo.json",
    ] {
        let content = fs::read(dir.join(file)).unwrap();
        let mut copy = content.clone();
        copy[0] ^= 1;
        substitute(&dir, file, &copy);
        let spoof = fs::read_to_string(dir.join("COMPLETE")).unwrap();
        assert_ne!(original, spoof.as_bytes());
        let check = verify(&repo, task.task(), &dir, Some(&spoof));
        check.expect("blocked", 2);
        verify(&repo, task.task(), &dir, None).expect("blocked", 2);
        assert_eq!(fs::read(dir.join(file)).unwrap(), copy);
        substitute(&dir, file, &content);
        assert_eq!(fs::read(dir.join("COMPLETE")).unwrap(), original);
    }
    fs::write(dir.join(".extra"), "do not execute\n").unwrap();
    verify(&repo, task.task(), &dir, None).expect("blocked", 2);
    fs::remove_file(dir.join(".extra")).unwrap();
    fs::remove_file(dir.join("COMPLETE")).unwrap();
    verify(&repo, task.task(), &dir, None).expect("blocked", 2);
    assert!(!dir.join("COMPLETE").exists());
    assert_eq!(repo.source(), SRC);
}

#[cfg(unix)]
#[test]
fn public_executable_and_aliased_payloads_and_destination_changes_are_rejected() {
    use std::os::unix::fs::{PermissionsExt, symlink};
    let repo = Repo::new();
    let task = repo.fix();
    let dir = repo.outside("forward");
    repo.run(
        &["export", task.task(), "--out", dir.to_str().unwrap()],
        &[],
    )
    .expect("answered", 0);
    let file = dir.join("change.patch");
    for mode in [0o644, 0o700] {
        fs::set_permissions(&file, fs::Permissions::from_mode(mode)).unwrap();
        verify(&repo, task.task(), &dir, None).expect("blocked", 2);
    }
    fs::set_permissions(&file, fs::Permissions::from_mode(0o600)).unwrap();
    let target = repo.outside("held");
    fs::hard_link(&file, &target).unwrap();
    verify(&repo, task.task(), &dir, None).expect("blocked", 2);
    fs::remove_file(&file).unwrap();
    symlink(&target, &file).unwrap();
    verify(&repo, task.task(), &dir, None).expect("blocked", 2);
    fs::remove_file(&file).unwrap();
    fs::rename(&target, &file).unwrap();
    verify(&repo, task.task(), &dir, None).expect("answered", 0);
    let inside = repo.work.join("inside");
    fs::rename(&dir, &inside).unwrap();
    verify(&repo, task.task(), &inside, None).expect("blocked", 2);
}
