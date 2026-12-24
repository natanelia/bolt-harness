//! Hash trusted build inputs once. No project being worked on by Bolt is read here.
//! Each controller still binds the selected policy, VM profile and exact image.
use sha2::{Digest, Sha256};

const INPUTS: &[&str] = &[
    "Cargo.lock",
    "Cargo.toml",
    "build.rs",
    "guest/suite.mjs",
    "guest/suite.py",
    "src/agent.rs",
    "src/codex.txt",
    "src/console.rs",
    "src/contract.rs",
    "src/contract/suite.rs",
    "src/edit.rs",
    "src/guest.rs",
    "src/main.rs",
    "src/mcp.rs",
    "src/problem.rs",
    "src/provider.rs",
    "src/provider/login.rs",
    "src/runtime.rs",
    "src/sink.rs",
    "src/source.rs",
    "src/source/disclosure.rs",
    "src/source/selection.rs",
    "src/store.rs",
    "src/store/recovery.rs",
    "src/ui.rs",
    "src/wire.rs",
];

fn main() {
    let mut root = Sha256::new();
    let mut part = |bytes: &[u8]| {
        root.update((bytes.len() as u64).to_le_bytes());
        root.update(bytes);
    };
    part(b"bolt.checker.sources/1");
    for &path in INPUTS {
        println!("cargo::rerun-if-changed={path}");
        part(path.as_bytes());
        part(&std::fs::read(path).unwrap_or_else(|e| panic!("Cannot bind {path}: {e}")));
    }
    println!(
        "cargo::rustc-env=BOLT_CHECKER_SOURCES={:x}",
        root.finalize()
    );
}
