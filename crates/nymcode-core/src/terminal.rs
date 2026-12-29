//! The editor borrows the user's normal screen only while a prompt is active.
//! The controller and password prompt always run in restored terminal mode.
use crate::editor::{Editor, ahead::Ahead};
use std::io;
#[cfg(windows)]
use std::io::Read;
use std::sync::{Arc, MutexGuard};
use std::sync::{
    Mutex,
    atomic::{AtomicBool, Ordering},
};
pub static INPUT: Mutex<()> = Mutex::new(());

#[cfg(unix)]
mod native {
    use super::*;
    pub struct Mode(libc::termios, libc::c_int);
    impl Mode {
        pub fn enter() -> io::Result<Self> {
            Self::configure(libc::TCSAFLUSH)
        }
        pub fn capture() -> io::Result<Self> {
            // Never let a stalled screen block cancellation. This transition
            // follows completed approvals and does not authorize new work.
            Self::configure(libc::TCSANOW)
        }
        fn configure(action: libc::c_int) -> io::Result<Self> {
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
            if action == libc::TCSANOW && unsafe { libc::tcflush(0, libc::TCIFLUSH) } != 0 {
                return Err(io::Error::last_os_error());
            }
            if unsafe { libc::tcsetattr(0, action, &editing) } != 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(Self(original, action))
        }
    }
    impl Drop for Mode {
        fn drop(&mut self) {
            // SAFETY: restore the same terminal's unmodified settings.
            unsafe {
                libc::tcsetattr(0, self.1, &self.0);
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
        input_or_notice(ms, None)
    }

    // A lookup closes a private pipe after posting its answer. Return
    // true only for stdin. If both are ready, process the key first so
    // it can cancel a selection that has not been displayed.
    pub(crate) fn input_or_notice(
        ms: i32,
        notice: Option<std::os::fd::BorrowedFd<'_>>,
    ) -> io::Result<bool> {
        use std::os::fd::AsRawFd;
        let mut readers = [libc::pollfd {
            fd: 0,
            events: libc::POLLIN,
            revents: 0,
        }; 2];
        let count = if let Some(signal) = notice {
            readers[1].fd = signal.as_raw_fd();
            2
        } else {
            1
        };
        // SAFETY: count is one or two. The borrowed descriptor stays
        // open throughout this call and poll writes only to this array.
        let rc = unsafe { libc::poll(readers.as_mut_ptr(), count, ms) };
        if rc < 0 {
            let err = io::Error::last_os_error();
            if err.kind() == io::ErrorKind::Interrupted {
                return Ok(false);
            }
            return Err(err);
        }
        Ok(rc > 0 && readers[0].revents != 0)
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
        pub fn capture() -> io::Result<Self> {
            // Windows console readiness may signal a resize without any
            // characters to read. Keep the nonblocking cooked watcher there.
            Err(io::ErrorKind::Unsupported.into())
        }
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
pub struct Watcher {
    drafts: Drafts,
    active: Option<std::sync::mpsc::SyncSender<bool>>,
    worker: Option<std::thread::JoinHandle<()>>,
}

impl Watcher {
    pub fn new(stop: std::sync::Arc<AtomicBool>) -> io::Result<Self> {
        use std::sync::mpsc::{self, RecvTimeoutError};
        let (active, events) = mpsc::sync_channel(0);
        let drafts = Drafts::default();
        let running = drafts.clone();
        let worker = std::thread::Builder::new()
            .name("nymcode-cancel".into())
            .stack_size(192 * 1024)
            .spawn(move || {
                let mut watching = false;
                loop {
                    if !watching || stop.load(Ordering::Acquire) {
                        let Ok(state) = events.recv() else { break };
                        watching = state;
                        continue;
                    }
                    match events.recv_timeout(std::time::Duration::from_millis(8)) {
                        Ok(state) => watching = state,
                        Err(RecvTimeoutError::Timeout) => {
                            if !running.poll(&stop) {
                                check_stop(&stop)
                            }
                        }
                        Err(RecvTimeoutError::Disconnected) => break,
                    }
                }
            })?;
        Ok(Self {
            active: Some(active),
            drafts,
            worker: Some(worker),
        })
    }

    pub fn drafts(&self) -> Drafts {
        self.drafts.clone()
    }

    pub fn during<T>(&self, action: impl FnOnce() -> T) -> io::Result<T> {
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

/// A single outstanding local draft, disjoint from submitted messages,
/// confirmations, tool arguments and the durable task record.
#[derive(Clone, Default)]
pub struct Drafts(Arc<Mutex<DraftSlot>>);

type Display = Box<dyn Fn(Option<String>) + Send>;
#[derive(Default)]
struct DraftSlot {
    ahead: Ahead,
    display: Option<Display>,
    columns: usize,
}

pub struct DraftGuard {
    drafts: Drafts,
    _mode: Mode,
    _lease: MutexGuard<'static, ()>,
}

impl DraftSlot {
    fn poll(&mut self, stop: &AtomicBool) {
        let Some(draw) = &self.display else { return };
        let mut dirty = false;
        let mut buf = [0_u8; 1024];
        for _ in 0..8 {
            match ready(0) {
                Ok(false) => break,
                Ok(true) => match read(&mut buf) {
                    Ok(0) | Err(_) => stop.store(true, Ordering::Release),
                    Ok(n) => {
                        dirty = true;
                        if self.ahead.read(&buf[..n]) {
                            stop.store(true, Ordering::Release);
                        }
                    }
                },
                Err(_) => stop.store(true, Ordering::Release),
            }
            if stop.load(Ordering::Acquire) {
                return;
            }
        }
        if !dirty && !self.ahead.visible() {
            return;
        }
        let cols = size().0;
        if dirty || self.columns != cols {
            self.columns = cols;
            draw(Some(self.ahead.render(cols)));
        }
    }
}

impl Drafts {
    /// Start only inside the model loop after any credential and trust
    /// prompts. The controller owns the terminal lease until guard drop.
    pub fn start(&self, display: impl Fn(Option<String>) + Send + 'static) -> Option<DraftGuard> {
        let lease = INPUT.try_lock().ok()?;
        let mut slot = self.0.lock().ok()?;
        let mode = Mode::capture().ok()?;
        display(Some(String::new()));
        *slot = DraftSlot {
            display: Some(Box::new(display)),
            columns: size().0,
            ..DraftSlot::default()
        };
        Some(DraftGuard {
            drafts: self.clone(),
            _mode: mode,
            _lease: lease,
        })
    }

    fn poll(&self, stop: &AtomicBool) -> bool {
        let Ok(mut slot) = self.0.lock() else {
            stop.store(true, Ordering::Release);
            return true;
        };
        if slot.display.is_none() {
            return false;
        }
        slot.poll(stop);
        true
    }

    pub fn restore(&self, editor: &mut Editor) -> Result<bool, &'static str> {
        let mut slot = self.0.lock().map_err(|_| "Lost the unsent draft.")?;
        if slot.display.is_some() {
            return Err("Draft is still active.");
        }
        editor.adopt(std::mem::take(&mut slot.ahead))
    }
}

impl Drop for DraftGuard {
    fn drop(&mut self) {
        if let Ok(mut slot) = self.drafts.0.lock()
            && let Some(draw) = slot.display.take()
        {
            draw(None);
        }
    }
}
