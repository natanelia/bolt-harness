//! Run a tiny Win32 process under the same console, independent of Bolt.
use std::{
    env, fs,
    io::Write,
    os::windows::process::CommandExt,
    process::{Command, ExitCode, Stdio},
    sync::atomic::{AtomicBool, Ordering},
    thread::sleep,
    time::{Duration, Instant},
};
use windows_sys::Win32::System::Console::{
    CTRL_BREAK_EVENT, GenerateConsoleCtrlEvent, SetConsoleCtrlHandler,
};
static RECEIVED: AtomicBool = AtomicBool::new(false);
unsafe extern "system" fn handle(n: u32) -> i32 {
    if n == CTRL_BREAK_EVENT {
        RECEIVED.store(true, Ordering::SeqCst);
        return 1;
    }
    0
}
fn child(mode: &str) -> ExitCode {
    if mode != "plain" {
        // SAFETY: callback touches only the process-lifetime atomic.
        assert_ne!(unsafe { SetConsoleCtrlHandler(Some(handle), 1) }, 0);
    }
    println!("ready");
    std::io::stdout().flush().unwrap();
    if mode != "signal" {
        sleep(Duration::from_millis(150));
        println!("no signal");
        return ExitCode::SUCCESS;
    }
    let now = Instant::now();
    while now.elapsed() < Duration::from_secs(3) {
        if RECEIVED.load(Ordering::SeqCst) {
            println!("received");
            return ExitCode::from(31);
        }
        sleep(Duration::from_millis(10))
    }
    println!("signal never seen");
    ExitCode::from(32)
}
fn trial(mode: &str) {
    let p = format!("observed-{mode}");
    let mut task = Command::new(env::current_exe().unwrap())
        .args(["--child", mode])
        .stdin(Stdio::null())
        .stdout(fs::File::create_new(&p).unwrap())
        .stderr(Stdio::null())
        .creation_flags(0x200)
        .spawn()
        .unwrap();
    let start = Instant::now();
    while fs::metadata(&p).unwrap().len() == 0 && start.elapsed() < Duration::from_secs(4) {
        sleep(Duration::from_millis(5));
    }
    println!(
        "{mode}   child ready = {}",
        fs::metadata(&p).unwrap().len() != 0
    );
    if mode == "signal" {
        let id = task.id();
        assert!(id > 0 && task.try_wait().unwrap().is_none());
        // SAFETY: nonzero identifier of this own, newly created test group.
        println!(
            "Ctrl+Break dispatched = {}",
            unsafe { GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, id) } != 0
        );
    }
    while start.elapsed() < Duration::from_secs(8) {
        if let Some(s) = task.try_wait().unwrap() {
            println!(
                "{mode}   exit {}   {:?}",
                s.code().unwrap(),
                fs::read_to_string(&p).unwrap()
            );
            return;
        }
        sleep(Duration::from_millis(20))
    }
    println!("{mode}   timed out   {:?}", fs::read_to_string(&p).unwrap());
    let _ = task.kill();
    let _ = task.wait();
}
fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    match args.next().as_deref() {
        Some("--child") => return child(&args.next().unwrap()),
        Some("--warm") => return ExitCode::SUCCESS,
        _ => (),
    };
    for mode in ["plain", "handler", "signal"] {
        trial(mode)
    }
    println!("CONTROL-FINISHED");
    ExitCode::SUCCESS
}
