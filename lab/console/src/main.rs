//! Black-box console probes against one explicitly supplied, trusted bh.
//! Only our own test child or its fresh Windows process group is a signal target.
use serde_json::Value;
use std::{
    fs,
    io::{BufRead, BufReader, Read},
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

#[cfg(windows)]
fn attach_console() {
    use windows_sys::Win32::System::Console::{AllocConsole, GetConsoleProcessList};
    let mut pid = 0;
    // SAFETY: pid points to one writable u32. AllocConsole attaches to the
    // current lab process only. Child and parent need to share a console.
    unsafe {
        if GetConsoleProcessList(&mut pid, 1) == 0 && AllocConsole() == 0 {
            println!(
                "Cannot allocate a new console: {}",
                std::io::Error::last_os_error()
            );
        }
        println!(
            "Console process count   {}",
            GetConsoleProcessList(&mut pid, 1)
        );
    }
}

fn interrupt(child: &mut Child) {
    assert!(child.try_wait().unwrap().is_none(), "Read already finished");
    let pid = child.id();
    assert!(pid > 0);
    #[cfg(windows)]
    {
        use windows_sys::Win32::System::Console::{CTRL_BREAK_EVENT, GenerateConsoleCtrlEvent};
        // SAFETY: The child is still owned, and was started in its own
        // process group. Never use 0, which broadcasts to the entire console.
        let delivered = unsafe { GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, pid) };
        assert_ne!(
            delivered,
            0,
            "Ctrl+Break unavailable: {}",
            std::io::Error::last_os_error()
        );
    }
    #[cfg(unix)]
    {
        let pid: i32 = pid.try_into().unwrap();
        // SAFETY: The pid is positive and belongs to this unreaped child.
        assert_eq!(unsafe { libc::kill(pid, libc::SIGINT) }, 0);
    }
}

fn run(exe: &Path, mode: &str) {
    let dir = tempfile::tempdir().unwrap();
    let file = dir.path().join("line.md");
    // Keep words short so all 320 previews are permitted. The answer
    // must exceed a 64 KiB pipe without failing the CLI's byte limit.
    const WORDS: usize = 32 * 1024;
    let data = b"aaaaaaaaaaaaaaa ".repeat(WORDS);
    fs::write(&file, &data).unwrap();
    let mut cmd = Command::new(exe);
    cmd.current_dir(dir.path())
        .args([
            "--json", "--state", "private", "ask", "--base", ".", "--path", "line.md", "--limit",
            "40",
        ])
        .stdin(Stdio::null())
        .stdout(Stdio::piped());
    for i in 1..=8 {
        cmd.arg("--query").arg("a".repeat(i));
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x200;
        cmd.creation_flags(CREATE_NEW_PROCESS_GROUP);
    }
    let errors = dir.path().join("errors");
    cmd.stderr(fs::File::create(&errors).unwrap());
    // The cancellation run has its own regular output, independent of the
    // stalled-pipe test. Read the real plan before sending any signal.
    let record = dir.path().join("events");
    let cancelling = mode == "interrupt";
    if cancelling {
        cmd.stdout(fs::File::create(&record).unwrap());
    }
    let mut child = cmd.spawn().unwrap();
    let mut stream: Box<dyn Read> = if cancelling {
        println!("Cancellation probe started");
        Box::new(fs::File::open(&record).unwrap())
    } else {
        Box::new(child.stdout.take().unwrap())
    };
    let mut stream = BufReader::new(&mut stream);
    let mut line = String::new();
    let launched = Instant::now();
    loop {
        let n = stream.read_line(&mut line).unwrap();
        if line.ends_with('\n') {
            break;
        }
        if !cancelling || launched.elapsed() > Duration::from_secs(15) {
            let _ = child.kill();
            let _ = child.wait();
            panic!("The test child did not deliver a plan");
        }
        if n == 0 {
            std::thread::sleep(Duration::from_millis(1));
        }
    }
    let plan: Value = serde_json::from_str(&line).unwrap();
    assert_eq!(plan["event"], "plan");
    assert_eq!(plan["seq"], 1);
    let start = Instant::now();
    if cancelling {
        println!("Read plan received");
        interrupt(&mut child);
        println!("Interrupt sent to test process");
    }
    if mode != "normal" {
        // During the stall, hold the pipe without draining response bytes.
        while child.try_wait().unwrap().is_none() {
            if start.elapsed() >= Duration::from_secs(15) {
                if cancelling {
                    let evidence = fs::read(&record).unwrap();
                    let status = evidence
                        .split(|b| *b == b'\n')
                        .nth(1)
                        .and_then(|v| serde_json::from_slice::<Value>(v).ok())
                        .and_then(|v| v["exit"].as_i64());
                    println!(
                        "Unconfirmed exit with {} bytes, terminal code {status:?}",
                        evidence.len()
                    );
                }
                let _ = child.kill();
                let _ = child.wait();
                panic!("The child did not confirm its exit in time");
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }
    let mut bytes = Vec::new();
    stream.take(256 * 1024 + 1).read_to_end(&mut bytes).unwrap();
    assert!(bytes.len() <= 256 * 1024);
    let status = child.wait().unwrap().code().unwrap();
    let elapsed = start.elapsed();
    let errors = fs::metadata(errors).unwrap().len();
    println!(
        "{mode}   exit {status}   {} answer bytes   {} ms after plan   {} stderr bytes",
        bytes.len(),
        elapsed.as_millis(),
        errors
    );
    assert_eq!(errors, 0);
    let terminal = serde_json::from_slice::<Value>(&bytes);
    if mode == "stall" {
        assert_eq!(status, 5);
        assert!(terminal.is_err(), "The test pipe was not full");
    } else {
        let answer = terminal.unwrap();
        assert_eq!(status, if cancelling { 130 } else { 0 });
        assert_eq!(answer["exit"], status);
        assert_eq!(answer["seq"], 2);
        assert_eq!(answer["event"], "terminal");
        assert_eq!(
            answer["status"],
            if cancelling { "cancelled" } else { "answered" }
        );
        if cancelling {
            assert!(answer.get("result").is_none());
        } else {
            assert!(bytes.len() > 65536, "Need a response larger than the pipe");
            let results = answer["result"]["results"].as_array().unwrap();
            assert_eq!(results.len(), 8);
            for (i, r) in results.iter().enumerate() {
                assert_eq!(r["matches"], WORDS * (15 / (i + 1)));
                assert_eq!(r["hits"].as_array().unwrap().len(), 40);
            }
        }
    }
    assert!(!dir.path().join("private").exists());
    assert_eq!(fs::read(&file).unwrap(), data);
}

fn main() {
    let exe = fs::canonicalize(std::env::args_os().nth(1).expect("supply the tested bh")).unwrap();
    assert!(exe.is_file());
    let mode = std::env::args().nth(2);
    assert!(matches!(
        mode.as_deref(),
        None | Some("--pipes" | "--interrupt")
    ));
    if mode.as_deref() != Some("--interrupt") {
        run(&exe, "normal");
        run(&exe, "stall");
        println!("PIPES-PASS");
    }
    if mode.as_deref() != Some("--pipes") {
        #[cfg(windows)]
        attach_console();
        run(&exe, "interrupt");
        println!("CONSOLE-PASS");
    }
}
