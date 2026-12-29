use super::*;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::{fs::OpenOptions, os::unix::fs::OpenOptionsExt};

fn example() -> Profile {
    Profile {
        schema: "bolt.local.launch/1".into(),
        fixture: true,
        nymcode: PathBuf::from("/trusted/nymcode"),
        python: PathBuf::from("/trusted/python"),
        bridge: PathBuf::from("/trusted/chat.py"),
        gguf: None,
        model: None,
        metadata: None,
        threads: 2,
        memory_mib: 128,
        guided: false,
        reuse_prefix: false,
    }
}

fn profile() -> (tempfile::TempDir, PathBuf) {
    let dir = tempfile::Builder::new()
        .permissions(PermissionsExt::from_mode(0o700))
        .tempdir_in("/tmp")
        .unwrap();
    let path = dir.path().join("model.json");
    let mut f = OpenOptions::new()
        .mode(0o600)
        .write(true)
        .create_new(true)
        .open(&path)
        .unwrap();
    f.write_all(&serde_json::to_vec(&example()).unwrap())
        .unwrap();
    (dir, path)
}

#[test]
fn reject_untrusted_profile_or_alias() {
    let (temp, path) = profile();
    assert!(Profile::load(&path).is_ok());
    assert!(Profile::load(Path::new("profile.json")).is_err());
    let link = temp.path().join("alias.json");
    symlink(&path, &link).unwrap();
    assert!(Profile::load(&link).is_err());
    fs::remove_file(&link).unwrap();
    fs::hard_link(&path, &link).unwrap();
    assert!(Profile::load(&path).is_err());
    fs::remove_file(link).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o640)).unwrap();
    assert!(Profile::load(&path).is_err());
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    fs::set_permissions(temp.path(), fs::Permissions::from_mode(0o755)).unwrap();
    assert!(Profile::load(&path).is_err());
}

#[test]
fn unknown_or_duplicate_fields_stop_startup() {
    let (_dir, path) = profile();
    let normal = fs::read_to_string(&path).unwrap();
    for name in [
        "extended",
        "threads",
        "memory_mib",
        "expiry",
        "key",
        "pid",
        "full_access",
    ] {
        let text = format!("{{\"{name}\":1,{}", &normal[1..]);
        fs::write(&path, text).unwrap();
        assert!(Profile::load(&path).is_err());
    }
    fs::write(&path, normal + &" ".repeat(PROFILE as usize)).unwrap();
    assert!(Profile::load(&path).is_err());
}

#[test]
fn cap_features_and_paths_are_independent() {
    for (name, value) in [
        ("threads", json!(17)),
        ("threads", json!(0)),
        ("memory_mib", json!(1_047_553)),
        ("memory_mib", json!(32)),
        ("schema", json!("bolt.local.launch/2")),
        ("guided", json!(true)),
        ("fixture", json!(false)),
        ("reuse_prefix", json!(true)),
        ("nymcode", json!("nymcode")),
        ("python", json!("/trusted/../bin/python")),
        ("bridge", json!("./chat.py")),
        ("model", json!("a".repeat(64))),
        ("gguf", json!("/weights")),
    ] {
        let mut input = serde_json::to_value(example()).unwrap();
        input[name] = value;
        let config: Profile = serde_json::from_value(input).unwrap();
        assert!(config.valid().is_err(), "{name}");
    }
}

#[test]
fn hold_original_model_descriptor_only() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("model.gguf");
    fs::write(&path, b"GGUForiginal").unwrap();
    let m = fs::metadata(&path).unwrap();
    let mut p = example();
    p.gguf = Some(path.clone());
    p.fixture = false;
    p.metadata = Some([
        m.dev(),
        m.ino(),
        m.size(),
        (m.mtime() * 1_000_000_000 + m.mtime_nsec()) as u64,
        (m.ctime() * 1_000_000_000 + m.ctime_nsec()) as u64,
    ]);
    p.model = Some("a".repeat(64));
    p.guided = true;
    p.reuse_prefix = true;
    p.valid().unwrap();
    let mut model = p.open_model().unwrap().unwrap();
    assert_eq!(model.metadata().unwrap().size(), 12);
    fs::rename(&path, temp.path().join("old")).unwrap();
    fs::write(&path, b"GGUFchanged!").unwrap();
    assert!(p.open_model().is_err());
    let mut data = vec![];
    model.read_to_end(&mut data).unwrap();
    assert_eq!(data, b"GGUForiginal");
    for value in ["A".repeat(64), "b".repeat(63), "g".repeat(64)] {
        p.model = Some(value);
        assert!(p.valid().is_err());
    }
}

#[test]
fn interpreter_sources_must_match_compiled_inputs() {
    let temp = tempfile::tempdir().unwrap();
    let file = temp.path().join("peer.py");
    fs::write(&file, PEER).unwrap();
    matches_file(&file, PEER).unwrap();
    let mut bad = PEER.to_vec();
    bad[0] ^= 1;
    fs::write(&file, bad).unwrap();
    assert!(matches_file(&file, PEER).is_err());
    assert!(payload(&[0; 4097]).is_err());
}
