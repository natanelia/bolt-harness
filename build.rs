//! Hash trusted build inputs once. No project being worked on by NymCode is read here.
//! Each controller still binds the selected policy, VM profile and exact image.
use sha2::{Digest, Sha256};

const INPUTS: &[&str] = &[
    "Cargo.lock",
    "Cargo.toml",
    "build.rs",
    "crates/nymcode-core/Cargo.toml",
    "crates/nymcode-core/src/disclosure.rs",
    "crates/nymcode-core/src/disclosure/markers_x86.rs",
    "crates/nymcode-core/src/disclosure/words_x86.rs",
    "crates/nymcode-core/src/editor.rs",
    "crates/nymcode-core/src/editor/ahead.rs",
    "crates/nymcode-core/src/editor/completion.rs",
    "crates/nymcode-core/src/editor/composer.rs",
    "crates/nymcode-core/src/editor/frame.rs",
    "crates/nymcode-core/src/editor/status.rs",
    "crates/nymcode-core/src/editor/transcript.rs",
    "crates/nymcode-core/src/lib.rs",
    "crates/nymcode-core/src/problem.rs",
    "crates/nymcode-core/src/projection.rs",
    "crates/nymcode-core/src/terminal.rs",
    "guest/suite.mjs",
    "guest/suite.py",
    "src/addons.rs",
    "src/addons/channel.rs",
    "src/addons/code.rs",
    "src/addons/code/parser.rs",
    "src/addons/code/tests.rs",
    "src/addons/extension.rs",
    "src/addons/mcp.rs",
    "src/addons/peer.rs",
    "src/addons/runner.rs",
    "src/addons/skill.rs",
    "src/agent.rs",
    "src/agent/sandbox.rs",
    "src/chat.rs",
    "src/chat/branch.rs",
    "src/chat/checkpoint.rs",
    "src/chat/checks.rs",
    "src/chat/completion.rs",
    "src/chat/confirm.rs",
    "src/chat/export.rs",
    "src/chat/learning.rs",
    "src/chat/login.rs",
    "src/chat/login/bedrock.rs",
    "src/chat/login/input.rs",
    "src/chat/memory.rs",
    "src/chat/mentions.rs",
    "src/chat/palette.rs",
    "src/chat/pick.rs",
    "src/chat/proposal.rs",
    "src/chat/proposal/tests.rs",
    "src/chat/review.rs",
    "src/chat/start.rs",
    "src/chat/statusline.rs",
    "src/chat/statusline/picker.rs",
    "src/chat/statusline/usage.rs",
    "src/chat/update.rs",
    "src/chat/welcome.rs",
    "src/codex.txt",
    "src/console.rs",
    "src/contract.rs",
    "src/contract/suite.rs",
    "src/contract/tests.rs",
    "src/contract/witness.rs",
    "src/edit.rs",
    "src/edit/focus.rs",
    "src/edit/line.rs",
    "src/edit/tests.rs",
    "src/guest.rs",
    "src/guest/info.rs",
    "src/guest/launcher.rs",
    "src/guidance.rs",
    "src/guidance/mention.rs",
    "src/host.rs",
    "src/main.rs",
    "src/mcp.rs",
    "src/obligation.rs",
    "src/policy.rs",
    "src/provider.rs",
    "src/provider/bedrock.rs",
    "src/provider/bedrock/auth.rs",
    "src/provider/bedrock/aws_cli.rs",
    "src/provider/bedrock/profiles.rs",
    "src/provider/bedrock/sigv4.rs",
    "src/provider/chatgpt.rs",
    "src/provider/chatgpt/browser.rs",
    "src/provider/chatgpt/identity.rs",
    "src/provider/chatgpt/key.rs",
    "src/provider/chatgpt/status.rs",
    "src/provider/chatgpt/stream.rs",
    "src/provider/chatgpt/vault.rs",
    "src/provider/chatgpt/vault/bedrock.rs",
    "src/provider/chatgpt/wire.rs",
    "src/provider/https.rs",
    "src/provider/instructions.rs",
    "src/provider/legacy.rs",
    "src/provider/legacy/stream.rs",
    "src/provider/local.rs",
    "src/provider/local/unix.rs",
    "src/provider/pages.ld",
    "src/recipe.rs",
    "src/recipe/esm.rs",
    "src/recipe/python.rs",
    "src/runtime.rs",
    "src/runtime/checks.rs",
    "src/runtime/deadline.rs",
    "src/runtime/diagnostics.rs",
    "src/runtime/path.rs",
    "src/runtime/pressure.rs",
    "src/sandbox.rs",
    "src/sandbox/layout.rs",
    "src/sandbox/runner.rs",
    "src/sink.rs",
    "src/source.rs",
    "src/source/across.rs",
    "src/source/catalog.rs",
    "src/source/glob.rs",
    "src/source/listing.rs",
    "src/source/native.rs",
    "src/source/scan.rs",
    "src/source/scan/activity.rs",
    "src/source/scan/folder.rs",
    "src/source/scan/lines.rs",
    "src/source/scan/matches.rs",
    "src/source/scan/paths.rs",
    "src/source/scan/pins.rs",
    "src/source/scan/readers.rs",
    "src/source/selection.rs",
    "src/store.rs",
    "src/store/display.rs",
    "src/store/follow.rs",
    "src/store/frames.rs",
    "src/store/history.rs",
    "src/store/impact.rs",
    "src/store/launcher.rs",
    "src/store/learn.rs",
    "src/store/meter.rs",
    "src/store/order.rs",
    "src/store/pool.rs",
    "src/store/publication.rs",
    "src/store/recent.rs",
    "src/store/recent/linux.rs",
    "src/store/recovery.rs",
    "src/store/regrade.rs",
    "src/store/retention.rs",
    "src/store/review.rs",
    "src/store/session.rs",
    "src/store/tokens.rs",
    "src/store/trust.rs",
    "src/store/watermark.rs",
    "src/ui.rs",
    "src/ui/conversation.rs",
    "src/wire.rs",
    "tests/fixtures/lanes/acceptance.json",
    "tests/fixtures/lanes/correct.patch",
    "tests/fixtures/lanes/graph.py",
];

// Zig ships libSystem for SDK-free macOS cross builds. Describe just
// the three public Keychain imports we use. At runtime the system Security
// framework supplies them. Native builds use the installed SDK.
fn keychain_imports() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("macos") || cfg!(target_os = "macos") {
        return;
    }
    println!("cargo::rerun-if-env-changed=SDKROOT");
    if std::env::var_os("SDKROOT").is_some() {
        return;
    }
    let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    let framework = out.join("Security.framework");
    std::fs::create_dir_all(&framework).unwrap();
    std::fs::write(framework.join("Security.tbd"), r#"--- !tapi-tbd
tbd-version: 4
targets: [ x86_64-macos, arm64-macos ]
install-name: '/System/Library/Frameworks/Security.framework/Versions/A/Security'
exports:
  - targets: [ x86_64-macos, arm64-macos ]
    symbols: [ _SecKeychainAddGenericPassword, _SecKeychainFindGenericPassword, _SecKeychainItemFreeContent ]
...
"#).unwrap();
    println!("cargo::rustc-link-search=framework={}", out.display());
}

fn main() {
    keychain_imports();
    assert!(
        INPUTS.windows(2).all(|pair| pair[0] < pair[1]),
        "Keep trusted build inputs unique and sorted"
    );
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("linux")
        && std::env::var("PROFILE").as_deref() == Ok("release")
    {
        let script = std::path::PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").unwrap())
            .join("src/provider/pages.ld");
        println!(
            "cargo:rustc-link-arg-bin=nymcode=-Wl,-T,{}",
            script.display()
        );
    }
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
        "cargo::rustc-env=NYMCODE_CHECKER_SOURCES={:x}",
        root.finalize()
    );
}
