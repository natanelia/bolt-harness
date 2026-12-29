//! The signed Mac installer owns the updater. No project path, model request
//! or tool output can choose the helper, repository, package or command.
const PREFIX: &str = "5.0.0-alpha.";

fn revision(version: &str) -> Option<u32> {
    let digits = version.strip_prefix(PREFIX)?;
    let n = digits.parse::<u32>().ok()?;
    (n > 0 && n <= 999999 && n.to_string() == digits).then_some(n)
}

fn newer(installed: &str, offered: &str) -> Option<u32> {
    let n = revision(offered)?;
    (n > revision(installed)?).then_some(n)
}

#[cfg(target_os = "macos")]
pub(super) use mac::Updates;

#[cfg(target_os = "macos")]
mod mac {
    use super::*;
    use crate::runtime::Limits;
    use std::{
        os::unix::fs::MetadataExt,
        path::Path,
        process::{Command, Stdio},
        sync::mpsc::{self, Receiver},
    };

    const VERSION: &str = env!("CARGO_PKG_VERSION");
    const HELPER: &str = concat!(
        "/Library/Application Support/NymCode/",
        env!("CARGO_PKG_VERSION"),
        "/update"
    );

    fn available() -> bool {
        std::env::current_exe().is_ok_and(|p| p == Path::new("/usr/local/bin/nymcode"))
            && Path::new(HELPER).ancestors().take(3).all(|p| {
                p.symlink_metadata().is_ok_and(|m| {
                    m.uid() == 0
                        && m.mode() & 0o022 == 0
                        && (if p == Path::new(HELPER) {
                            m.is_file()
                        } else {
                            m.is_dir()
                        })
                })
            })
    }

    fn invoke(action: &str, number: u32) -> String {
        let Some(home) = std::env::var_os("HOME").filter(|h| Path::new(h).is_absolute()) else {
            return String::new();
        };
        let output = Command::new(HELPER)
            .current_dir("/")
            .env_clear()
            .env("HOME", home)
            .env("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
            .args([action, &number.to_string()])
            .stdin(Stdio::null())
            .stderr(Stdio::null())
            .output();
        match output {
            Ok(o) if o.status.success() && o.stdout.len() < 64 => {
                String::from_utf8_lossy(&o.stdout).trim().to_owned()
            }
            _ => String::new(),
        }
    }

    pub(in super::super) struct Updates {
        enabled: bool,
        pending: Option<Receiver<String>>,
        offer: Option<u32>,
    }

    impl Updates {
        pub(in super::super) fn open(limits: &Limits) -> Self {
            let enabled =
                !limits.bare && !limits.no_history && limits.policy_id.is_none() && available();
            let mut this = Self {
                enabled,
                pending: None,
                offer: None,
            };
            if enabled {
                let (tx, rx) = mpsc::sync_channel(1);
                if std::thread::Builder::new()
                    .name("nymcode-update".into())
                    .spawn(move || {
                        let _ = tx.send(invoke("startup", 0));
                    })
                    .is_ok()
                {
                    this.pending = Some(rx);
                }
            }
            this
        }

        pub(in super::super) fn poll(&mut self) -> Option<String> {
            let result = self.pending.as_ref()?.try_recv().ok()?;
            self.pending = None;
            self.offer(&result)
        }

        fn offer(&mut self, result: &str) -> Option<String> {
            self.offer = newer(VERSION, result);
            self.offer
                .map(|n| format!("NymCode {PREFIX}{n} available · /update install to upgrade"))
        }

        fn show(&mut self, result: &str) {
            if let Some(message) = self.offer(result) {
                println!("  {message}");
            } else {
                match result {
                    "current" => println!("  No newer Mac installer found for NymCode {VERSION}."),
                    "off" => println!("  Automatic checks off."),
                    "installed" => println!(
                        "  NymCode updated. Restart NymCode when ready. This chat is still on {VERSION}."
                    ),
                    "failed" => println!(
                        "  Update cancelled or verification failed. Check the installed version before retrying."
                    ),
                    _ => println!(
                        "  Cannot read the local update folder. Check ~/Library/Application Support/NymCode/Updates."
                    ),
                }
            }
        }

        pub(in super::super) fn command(&mut self, arg: &str) {
            if !self.enabled || !available() {
                println!(
                    "  Updates require the signed Mac installer and an unmanaged chat with history."
                );
                return;
            }
            let (action, n) = match arg {
                "" => ("check", 0),
                "off" | "on" => (arg, 0),
                "install" => {
                    let Some(n) = self.offer else {
                        println!("  Run /update first to review the available version.");
                        return;
                    };
                    ("install", n)
                }
                _ => {
                    println!(
                        "  /update checks this Mac · /update on enables startup prompts · /update off disables them"
                    );
                    return;
                }
            };
            self.pending = None;
            if action == "install" {
                println!(
                    "  Preparing NymCode {PREFIX}{n}. macOS will ask for administrator approval."
                );
            } else if action == "on" {
                println!("  Enabling local update prompts. Use /update off to stop.");
            } else if action != "off" {
                println!("  Checking this Mac for an update…");
            }
            self.show(&invoke(action, n));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn offers_are_strictly_newer_canonical_preview_numbers() {
        let current = "5.0.0-alpha.15";
        assert_eq!(newer(current, "5.0.0-alpha.100"), Some(100));
        for s in [
            "15", "9", "015", "016", "+16", "0", "1000000", "16\n17", "16;exit", "16/../x",
            "16\x1b",
        ] {
            assert_eq!(newer(current, &format!("{PREFIX}{s}")), None);
        }
        assert_eq!(newer(current, "6.0.0-alpha.16"), None);
    }
}
