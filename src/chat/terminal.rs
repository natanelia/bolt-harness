//! The editor borrows the user's normal screen only while a prompt is active.
//! The controller and password prompt always run in restored terminal mode.
use std::io;
#[cfg(windows)]
use std::io::Read;
use std::sync::{
    Mutex,
    atomic::{AtomicBool, Ordering},
};
pub(crate) static INPUT: Mutex<()> = Mutex::new(());

#[cfg(unix)]
mod native {
    use super::*;
    pub struct Mode(libc::termios);
    impl Mode {
        pub fn enter() -> io::Result<Self> {
            let mut original = std::mem::MaybeUninit::uninit();
            // SAFETY: fd 0 is an open terminal and the output is only read on success.
            if unsafe { libc::tcgetattr(0, original.as_mut_ptr()) } != 0 {
                return Err(io::Error::last_os_error());
            }
            let original = unsafe { original.assume_init() };
            let mut editing = original;
            editing.c_lflag &= !(libc::ICANON | libc::ECHO | libc::IEXTEN | libc::ISIG);
            editing.c_iflag &= !(libc::IXON | libc::ICRNL | libc::INLCR | libc::IGNCR);
            editing.c_cc[libc::VMIN] = 1;
            editing.c_cc[libc::VTIME] = 0;
            // Discard keys queued during a previous action.
            if unsafe { libc::tcsetattr(0, libc::TCSAFLUSH, &editing) } != 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(Self(original))
        }
    }
    impl Drop for Mode {
        fn drop(&mut self) {
            // SAFETY: restore the same terminal's unmodified settings.
            unsafe {
                libc::tcsetattr(0, libc::TCSAFLUSH, &self.0);
            }
        }
    }
    pub fn size() -> (usize, usize) {
        let mut size = std::mem::MaybeUninit::<libc::winsize>::uninit();
        // SAFETY: ioctl fills this winsize on success.
        if unsafe { libc::ioctl(1, libc::TIOCGWINSZ, &mut size) } == 0 {
            let s = unsafe { size.assume_init() };
            if s.ws_col != 0 && s.ws_row != 0 {
                return (s.ws_col.into(), s.ws_row.into());
            }
        }
        (80, 24)
    }
    pub fn ready(ms: i32) -> io::Result<bool> {
        let mut fd = libc::pollfd {
            fd: 0,
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one pollfd with storage for all requested events.
        let rc = unsafe { libc::poll(&mut fd, 1, ms) };
        if rc < 0 {
            let err = io::Error::last_os_error();
            if err.kind() == io::ErrorKind::Interrupted {
                return Ok(false);
            }
            return Err(err);
        }
        Ok(rc > 0)
    }
    pub fn read(buf: &mut [u8]) -> io::Result<usize> {
        // Avoid the stdio prefetch buffer. A following password belongs to
        // the vault alone, even if another prompt uses the same tty.
        let n = unsafe { libc::read(0, buf.as_mut_ptr().cast(), buf.len()) };
        if n < 0 {
            Err(io::Error::last_os_error())
        } else {
            Ok(n as usize)
        }
    }
}

#[cfg(windows)]
mod native {
    use super::*;
    use windows_sys::Win32::System::Console::*;
    use windows_sys::Win32::System::Threading::WaitForSingleObject;
    pub struct Mode(u32, u32);
    impl Mode {
        pub fn enter() -> io::Result<Self> {
            // SAFETY: borrowed console handles. Restore both modes on every exit.
            unsafe {
                let i = GetStdHandle(STD_INPUT_HANDLE);
                let o = GetStdHandle(STD_OUTPUT_HANDLE);
                let (mut a, mut b) = (0, 0);
                if GetConsoleMode(i, &mut a) == 0 || GetConsoleMode(o, &mut b) == 0 {
                    return Err(io::Error::last_os_error());
                }
                let guard = Mode(a, b);
                let m = (a | ENABLE_VIRTUAL_TERMINAL_INPUT)
                    & !(ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_PROCESSED_INPUT);
                if SetConsoleMode(i, m) == 0
                    || SetConsoleMode(o, b | ENABLE_VIRTUAL_TERMINAL_PROCESSING) == 0
                {
                    return Err(io::Error::last_os_error());
                }
                if FlushConsoleInputBuffer(i) == 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(guard)
            }
        }
    }
    impl Drop for Mode {
        fn drop(&mut self) {
            unsafe {
                let i = GetStdHandle(STD_INPUT_HANDLE);
                FlushConsoleInputBuffer(i);
                SetConsoleMode(i, self.0);
                SetConsoleMode(GetStdHandle(STD_OUTPUT_HANDLE), self.1);
            }
        }
    }
    pub fn size() -> (usize, usize) {
        unsafe {
            let mut s = CONSOLE_SCREEN_BUFFER_INFO::default();
            if GetConsoleScreenBufferInfo(GetStdHandle(STD_OUTPUT_HANDLE), &mut s) != 0 {
                return (
                    (s.srWindow.Right - s.srWindow.Left + 1) as usize,
                    (s.srWindow.Bottom - s.srWindow.Top + 1) as usize,
                );
            }
        }
        (80, 24)
    }
    pub fn ready(ms: i32) -> io::Result<bool> {
        match unsafe { WaitForSingleObject(GetStdHandle(STD_INPUT_HANDLE), ms as u32) } {
            0 => Ok(true),
            258 => Ok(false),
            _ => Err(io::Error::last_os_error()),
        }
    }
    pub fn read(buf: &mut [u8]) -> io::Result<usize> {
        io::stdin().read(buf)
    }
}
pub use native::*;

/// Only one command uses the terminal at a time. Both transitions use a
/// rendezvous. A completed pause means the worker has left INPUT and will
/// not poll, read or process any more keys until the next activation.
pub(super) struct Watcher {
    active: Option<std::sync::mpsc::SyncSender<bool>>,
    worker: Option<std::thread::JoinHandle<()>>,
}

impl Watcher {
    pub(super) fn new(stop: std::sync::Arc<AtomicBool>) -> io::Result<Self> {
        use std::sync::mpsc::{self, RecvTimeoutError};
        let (active, events) = mpsc::sync_channel(0);
        let worker = std::thread::Builder::new()
            .name("bh-cancel".into())
            .stack_size(192 * 1024)
            .spawn(move || {
                let mut watching = false;
                loop {
                    if !watching || stop.load(Ordering::Acquire) {
                        let Ok(state) = events.recv() else { break };
                        watching = state;
                        continue;
                    }
                    match events.recv_timeout(std::time::Duration::from_millis(20)) {
                        Ok(state) => watching = state,
                        Err(RecvTimeoutError::Timeout) => check_stop(&stop),
                        Err(RecvTimeoutError::Disconnected) => break,
                    }
                }
            })?;
        Ok(Self {
            active: Some(active),
            worker: Some(worker),
        })
    }

    pub(super) fn during<T>(&self, action: impl FnOnce() -> T) -> io::Result<T> {
        let send = |active| {
            self.active
                .as_ref()
                .unwrap()
                .send(active)
                .map_err(|_| io::Error::other("Terminal cancellation monitor stopped."))
        };
        send(true)?;
        let result = action();
        send(false)?;
        Ok(result)
    }
}

impl Drop for Watcher {
    fn drop(&mut self) {
        self.active.take();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

// The only accepted input is cancellation. No approvals, task requests
// or data are carried between invocations.
fn check_stop(stop: &AtomicBool) {
    #[cfg(unix)]
    if let Ok(_lease) = INPUT.try_lock()
        && ready(0).unwrap_or(false)
    {
        let mut bytes = [0; 4096];
        match read(&mut bytes) {
            Ok(0) | Err(_) => stop.store(true, Ordering::Release),
            Ok(n) if bytes[..n].trim_ascii() == b"/stop" => stop.store(true, Ordering::Release),
            _ => {}
        }
    }
    #[cfg(windows)]
    if let Ok(_lease) = INPUT.try_lock() {
        // Only consume a complete control line. A blocking cooked read
        // here could race a vault unlock or delay return to the editor.
        use windows_sys::Win32::System::Console::*;
        unsafe {
            let input = GetStdHandle(STD_INPUT_HANDLE);
            let mut records = [INPUT_RECORD::default(); 128];
            let mut count = 0;
            if PeekConsoleInputW(input, records.as_mut_ptr(), 128, &mut count) != 0 {
                let mut line = Vec::new();
                for r in &records[..count as usize] {
                    if r.EventType as u32 == KEY_EVENT && r.Event.KeyEvent.bKeyDown != 0 {
                        let c = r.Event.KeyEvent.uChar.UnicodeChar;
                        if c == 13 {
                            if line == "/stop".encode_utf16().collect::<Vec<_>>() {
                                stop.store(true, Ordering::Release);
                            }
                            FlushConsoleInputBuffer(input);
                            break;
                        }
                        if c != 0 {
                            line.push(c);
                        }
                    }
                }
            }
        }
    }
}
