//! First launch of the optional Linux distribution. A saved selection is
//! separate from a connection and grants no project or network permission.
use super::*;
use rustix::{
    fs::{CWD, mkdirat},
    termios::{LocalModes, QueueSelector, tcflush, tcgetattr},
};
use std::io::IsTerminal;

type Setup<T> = Result<T, &'static str>;
const PRIVATE: &str = "Use a private ~/.config/nymcode-local directory you own (0700), outside the project and without links.";
const CONFIG: &str = "Cannot open ~/.config/nymcode-local/coder.json. Check its permissions, model and original installation.";
const ENTRY: &str = "Enter one complete absolute path or a path starting with ~/.";

fn location(line: &str, home: &Path) -> Setup<PathBuf> {
    if line.is_empty() || !line.chars().all(|c| {
        !c.is_control() && !matches!(c, '\u{200b}'..='\u{200f}'|'\u{2028}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}')
    }) {
        return Err(ENTRY);
    }
    let path = match line.strip_prefix("~/") {
        Some(suffix) if !suffix.starts_with('/') => home.join(suffix),
        _ => PathBuf::from(line),
    };
    if !trusted(&path) || path.file_name().is_none() {
        return Err(ENTRY);
    }
    Ok(path)
}

fn ask(label: &str, home: &Path) -> Setup<PathBuf> {
    let stdin = io::stdin();
    // Do not take a second path from a previous multi-line submission.
    tcflush(&stdin, QueueSelector::IFlush).map_err(|_| ENTRY)?;
    print!("{label}  › ");
    io::stdout().flush().map_err(|_| ENTRY)?;
    let mut data = [0; 4096];
    let n = rustix::io::read(&stdin, &mut data[..]).map_err(|_| ENTRY)?;
    if n == 0 || n == data.len() || data[n - 1] != b'\n' {
        return Err(ENTRY);
    }
    location(
        std::str::from_utf8(&data[..n - 1]).map_err(|_| ENTRY)?,
        home,
    )
}

fn personal(dir: &File) -> Setup<()> {
    let m = dir.metadata().map_err(|_| PRIVATE)?;
    if !m.is_dir() || m.uid() != geteuid().as_raw() || m.mode() & 0o022 != 0 {
        return Err(PRIVATE);
    }
    Ok(())
}

fn child(parent: &File, name: &str) -> Setup<File> {
    match mkdirat(parent, name, Mode::from_raw_mode(0o700)) {
        Ok(()) | Err(rustix::io::Errno::EXIST) => {}
        Err(_) => return Err(PRIVATE),
    }
    let dir = checked(parent, Path::new(name), true).map_err(|_| PRIVATE)?;
    personal(&dir)?;
    Ok(dir)
}

fn ensure_private(home: &Path) -> Setup<()> {
    let dir = checked(CWD, home, true).map_err(|_| PRIVATE)?;
    personal(&dir)?;
    let config = child(&dir, ".config")?;
    let folder = child(&config, "nymcode-local")?;
    owner(&folder, true).map_err(|_| PRIVATE)
}

fn outside(path: &Path, project: &Path) -> bool {
    trusted(path)
        && !path.starts_with(project)
        && path
            .canonicalize()
            .is_ok_and(|real| !real.starts_with(project) && real.is_file())
}

fn configure(home: &Path, project: &Path, path: &Path, app: &Path, script: &Path) -> Setup<()> {
    let interactive = io::stdin().is_terminal()
        && io::stdout().is_terminal()
        && tcgetattr(io::stdin()).is_ok_and(|a| a.local_modes.contains(LocalModes::ICANON));
    if !interactive {
        return Err(
            "Open nymcode-local in a terminal to choose a model or supply a saved profile path.",
        );
    }
    if !outside(app, project)
        || !outside(script, project)
        || matches_file(script, BRIDGE).is_err()
        || matches_file(&script.with_file_name("peer.py"), PEER).is_err()
    {
        return Err(
            "Keep nymcode-local, nymcode and the matching integrations folder together outside your project.",
        );
    }
    println!("\nNymCode Local\n\nUse a model on this computer. No download or sign-in.");
    println!("Enter two trusted paths outside this project. Use / or ~/ to start each path.\n");
    let model = ask("GGUF file", home)?;
    if !outside(&model, project) || checked(CWD, &model, false).is_err() {
        return Err("Choose a regular GGUF file outside the project without links.");
    }
    println!("\nChoose Python 3.11+ with CPU llama-cpp-python 0.3.19.");
    println!("This interpreter will run under your account and save your model selection.");
    let python = ask("Python executable", home)?;
    if !outside(&python, project) {
        return Err("Choose a trusted Python installation outside this project.");
    }
    ensure_private(home)?;
    // Use the existing isolated setup path, including the full content
    // digest, CPU package version and no-replace owner-only profile install.
    println!("\nChecking the model…");
    let result = Command::new(python)
        .env_clear()
        .env("HOME", home)
        .env("LANG", "C.UTF-8")
        .env("PATH", "/usr/bin:/bin")
        .current_dir(app.parent().ok_or(CONFIG)?)
        .arg("-IB")
        .arg(script)
        .arg(app)
        .arg("--gguf")
        .arg(model)
        .arg("--save-profile")
        .arg(path)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    if !result.is_ok_and(|s| s.success()) {
        return Err(
            "Setup failed. Check the GGUF file, Python environment and 4096 MiB limit in LOCAL.md.",
        );
    }
    tcflush(io::stdin(), QueueSelector::IFlush).map_err(|_| ENTRY)?;
    println!("Saved for next time. Project permissions stay separate.\n");
    Ok(())
}

pub(super) fn default_profile() -> Setup<Profile> {
    let home = PathBuf::from(env::var_os("HOME").ok_or(PRIVATE)?);
    let project = env::current_dir().map_err(|_| PRIVATE)?;
    let path = home.join(".config/nymcode-local/coder.json");
    if !trusted(&home) || path.starts_with(&project) {
        return Err(PRIVATE);
    }
    let exe = env::current_exe().map_err(|_| CONFIG)?;
    let app = exe.with_file_name("nymcode");
    let script = exe.with_file_name("integrations/local/chat.py");
    match path.try_exists() {
        Ok(true) => {}
        Ok(false) => configure(&home, &project, &path, &app, &script)?,
        Err(_) => return Err(CONFIG),
    }
    let profile = Profile::load(&path).map_err(|_| CONFIG)?;
    if profile.fixture || profile.nymcode != app || profile.bridge != script {
        return Err(CONFIG);
    }
    Ok(profile)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};

    #[test]
    fn exact_names_or_home_without_shell_expansion() {
        let home = Path::new("/home/me");
        for bad in [
            "",
            "/a/../b",
            "relative",
            "~/../b",
            "~//x",
            "/x\n/a",
            "x",
            "/x\u{202e}y",
            "/",
        ] {
            assert!(location(bad, home).is_err());
        }
        for (src, expected) in [
            ("~/My Model.gguf", "/home/me/My Model.gguf"),
            ("/a/$var", "/a/$var"),
        ] {
            assert_eq!(location(src, home).unwrap(), Path::new(expected));
        }
    }

    #[test]
    fn default_directory_is_private_or_refused() {
        let d = tempfile::tempdir().unwrap();
        let home = d.path();
        let folder = home.join(".config/nymcode-local");
        ensure_private(home).unwrap();
        ensure_private(home).unwrap();
        assert_eq!(folder.metadata().unwrap().mode() & 0o777, 0o700);
        fs::set_permissions(&folder, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(ensure_private(home).is_err());
        let other = tempfile::tempdir().unwrap();
        symlink(home.join(".config"), other.path().join(".config")).unwrap();
        assert!(ensure_private(other.path()).is_err());
    }

    #[test]
    fn no_project_runtime_even_through_an_alias() {
        let d = tempfile::tempdir().unwrap();
        let home = d.path();
        let project = home.join("project");
        fs::create_dir(&project).unwrap();
        fs::write(project.join("python"), b"").unwrap();
        symlink(project.join("python"), home.join("indirect")).unwrap();
        assert!(!outside(&home.join("indirect"), &project));
        assert!(!outside(&project.join("python"), &project));
    }
}
