//! A slow terminal cannot own the dispatch or cancellation thread.
//! Enqueue at most a fixed number of bounded frames. Plans are acknowledged
//! before work starts. A stalled receiver gets a finite flush window.
use std::{
    io::{self, Write},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
        mpsc::{self, SyncSender},
    },
    thread,
    time::Duration,
};

const CAPACITY: usize = 256 * 1024;
const CONTROL: usize = 96 * 1024;
type Draft = Arc<Mutex<Option<Option<String>>>>;

enum Message {
    Text(Vec<u8>),
    Redraw(Draft),
    Barrier,
    Stop,
}
pub struct Sink {
    pending: Arc<AtomicUsize>,
    tx: SyncSender<Message>,
    flushed: mpsc::Receiver<()>,
    broken: Arc<AtomicBool>,
    cancel: Option<Arc<AtomicBool>>,
    worker: Option<thread::JoinHandle<()>>,
}

impl Sink {
    pub fn stdout() -> Self {
        #[cfg(unix)]
        {
            use std::os::fd::AsFd;
            if let Ok(fd) = io::stdout().as_fd().try_clone_to_owned() {
                return Self::new(std::fs::File::from(fd));
            }
        }
        #[cfg(windows)]
        {
            use std::{io::IsTerminal, os::windows::io::AsHandle};
            // Keep the console's UTF-16 adapter, but avoid holding the global
            // stdout lock at process shutdown if a redirected pipe stalls.
            let stdout = io::stdout();
            if !stdout.is_terminal()
                && let Ok(handle) = stdout.as_handle().try_clone_to_owned()
            {
                return Self::new(std::fs::File::from(handle));
            }
        }
        Self::new(io::stdout())
    }
    fn new(mut out: impl Write + Send + 'static) -> Self {
        let (tx, rx) = mpsc::sync_channel(32);
        let (done, flushed) = mpsc::sync_channel(1);
        let pending = Arc::new(AtomicUsize::new(0));
        let broken = Arc::new(AtomicBool::new(false));
        let count = pending.clone();
        let fail = broken.clone();
        let worker = thread::Builder::new()
            .name("nymcode-output".into())
            .stack_size(192 * 1024)
            .spawn(move || {
                let mut line = None::<String>;
                let clear = b"\r\x1b[2K";
                for msg in rx {
                    match msg {
                        Message::Text(text) => {
                            let result = (|| -> io::Result<()> {
                                if let Some(overlay) = line.as_ref().filter(|s| !s.is_empty()) {
                                    out.write_all(clear)?;
                                    out.write_all(&text)?;
                                    out.write_all(overlay.as_bytes())?;
                                } else {
                                    out.write_all(&text)?;
                                }
                                out.flush()
                            })();
                            count.fetch_sub(text.capacity(), Ordering::Release);
                            if result.is_err() {
                                fail.store(true, Ordering::Release);
                                break;
                            }
                        }
                        Message::Redraw(slot) => {
                            let next = slot.lock().ok().and_then(|mut s| s.take()).flatten();
                            let result = (|| -> io::Result<()> {
                                if line.as_ref().is_some_and(|s| !s.is_empty()) {
                                    out.write_all(clear)?;
                                }
                                if line.is_some() != next.is_some() {
                                    out.write_all(if next.is_some() {
                                        b"\x1b[?2004h"
                                    } else {
                                        b"\x1b[?2004l"
                                    })?;
                                }
                                if let Some(text) = &next {
                                    out.write_all(text.as_bytes())?;
                                }
                                out.flush()
                            })();
                            line = next;
                            count.fetch_sub(1, Ordering::Release);
                            if result.is_err() {
                                fail.store(true, Ordering::Release);
                                break;
                            }
                        }
                        Message::Stop => break,
                        Message::Barrier => {
                            let _ = done.try_send(());
                        }
                    }
                }
            });
        if worker.is_err() {
            broken.store(true, Ordering::Release)
        }
        Self {
            tx,
            flushed,
            pending,
            broken,
            cancel: None,
            worker: worker.ok(),
        }
    }
    /// One coalesced, ephemeral line beneath the transcript. A key never
    /// waits on the display or allocates another output queue. The same
    /// writer owns both redraw and progress, even with a stalled terminal.
    pub(crate) fn draft_line(&self) -> impl Fn(Option<String>) + Send + 'static {
        let tx = self.tx.clone();
        let pending = self.pending.clone();
        let broken = self.broken.clone();
        let slot: Draft = Arc::default();
        move |line| {
            if broken.load(Ordering::Acquire) {
                return;
            }
            let Ok(mut latest) = slot.lock() else { return };
            if latest.replace(line).is_some() {
                return;
            }
            pending.fetch_add(1, Ordering::AcqRel);
            if tx.try_send(Message::Redraw(slot.clone())).is_err() {
                pending.fetch_sub(1, Ordering::Release);
                broken.store(true, Ordering::Release);
            }
        }
    }
    pub fn write(&self, text: String, control: bool) {
        self.encoded(text.into_bytes(), control);
    }
    pub fn encoded(&self, mut frame: Vec<u8>, control: bool) {
        let cap = if control {
            CAPACITY
        } else {
            CAPACITY - CONTROL
        };
        if frame.len() >= cap || self.broken.load(Ordering::Acquire) {
            self.broken.store(true, Ordering::Release);
            return;
        }
        frame.reserve_exact(1);
        frame.push(b'\n');
        if frame.capacity() > cap {
            frame.shrink_to_fit();
        }
        self.enqueue(frame, control);
    }
    /// Emit one fixed glyph without a newline. The confirmation prompt
    /// has already passed its flush barrier. Never enqueue the actual key.
    pub(crate) fn confirmation_tick(&self) -> bool {
        self.enqueue("•".as_bytes().to_vec(), false);
        !self.broken.load(Ordering::Acquire)
    }
    /// Only read pages may be pipelined. The following prompt or terminal
    /// event acknowledges the entire ordered stream before accepting input.
    pub fn page(&self, frame: Vec<u8>) -> bool {
        self.enqueue(frame, false);
        !self.broken.load(Ordering::Acquire)
    }
    fn enqueue(&self, frame: Vec<u8>, control: bool) {
        let bytes = frame.capacity();
        let cap = if control {
            CAPACITY
        } else {
            CAPACITY - CONTROL
        };
        if self.broken.load(Ordering::Acquire) {
            return;
        }
        // One foreground producer. The writer can only lower the count.
        if bytes > cap {
            self.broken.store(true, Ordering::Release);
            return;
        }
        if self.pending.load(Ordering::Acquire).saturating_add(bytes) > cap && !self.sync() {
            return;
        }
        self.pending.fetch_add(bytes, Ordering::AcqRel);
        if self.tx.try_send(Message::Text(frame)).is_err() {
            self.pending.fetch_sub(bytes, Ordering::Release);
            self.broken.store(true, Ordering::Release);
        }
    }
    /// A failed or timed-out barrier poisons this writer permanently.
    pub fn idle(&self) -> bool {
        !self.broken.load(Ordering::Acquire) && self.pending.load(Ordering::Acquire) == 0
    }
    pub fn watch_cancel(&mut self, cancel: &Arc<AtomicBool>) {
        self.cancel = Some(cancel.clone());
    }
    pub fn cancelled(&self) -> bool {
        self.cancel
            .as_ref()
            .is_some_and(|flag| flag.load(Ordering::SeqCst))
    }
    pub fn sync(&self) -> bool {
        self.acknowledge(None)
    }
    pub fn acknowledge(&self, clock: Option<&crate::runtime::Clock>) -> bool {
        if self.broken.load(Ordering::Acquire) {
            return false;
        }
        // Only one producer can call sync. A timeout permanently closes it,
        // so a late acknowledgement can never satisfy a second barrier.
        let ok = self.tx.try_send(Message::Barrier).is_ok()
            && match clock {
                None if self.cancel.is_none() => self
                    .flushed
                    .recv_timeout(Duration::from_millis(1250))
                    .is_ok(),
                clock => {
                    // Allow a cancellation receipt to reach a responsive
                    // client. Only consult the flag when the writer stalls.
                    let deadline = crate::runtime::Deadline::after(Duration::from_millis(1250));
                    loop {
                        match self.flushed.recv_timeout(Duration::from_millis(15)) {
                            Ok(()) => break true,
                            Err(mpsc::RecvTimeoutError::Timeout)
                                if !deadline.expired()
                                    && !self.cancelled()
                                    && clock.is_none_or(|c| c.guard().is_ok()) =>
                            {
                                continue;
                            }
                            Err(_) => break false,
                        }
                    }
                }
            };
        if !ok {
            self.broken.store(true, Ordering::Release)
        }
        ok
    }
}

impl Drop for Sink {
    fn drop(&mut self) {
        // There are no more producers. The worker only decrements pending
        // after flushing. Never wait for a writer stuck on a full pipe.
        if self.pending.load(Ordering::Acquire) == 0
            && let Some(worker) = self.worker.take()
            && !matches!(
                self.tx.try_send(Message::Stop),
                Err(mpsc::TrySendError::Full(_))
            )
        {
            let _ = worker.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn draft_updates_coalesce_behind_a_stalled_writer_and_clear_before_the_receipt() {
        struct Held {
            buf: Arc<Mutex<Vec<u8>>>,
            ready: mpsc::Sender<()>,
            resume: Option<mpsc::Receiver<()>>,
        }
        impl Write for Held {
            fn write(&mut self, data: &[u8]) -> io::Result<usize> {
                if let Some(rx) = self.resume.take() {
                    self.ready.send(()).unwrap();
                    rx.recv_timeout(Duration::from_secs(5)).unwrap();
                }
                self.buf.lock().unwrap().extend_from_slice(data);
                Ok(data.len())
            }
            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }
        let buf: Arc<Mutex<Vec<u8>>> = Arc::default();
        let (ready, wait) = mpsc::channel();
        let (resume, pause) = mpsc::channel();
        let sink = Sink::new(Held {
            buf: buf.clone(),
            ready,
            resume: Some(pause),
        });
        let update = sink.draft_line();
        sink.write("begin".to_string(), true);
        wait.recv_timeout(Duration::from_secs(2)).unwrap();
        for n in 0..5000 {
            update(Some(format!("draft {n}")));
        }
        assert!(sink.pending.load(Ordering::Relaxed) < 32);
        resume.send(()).unwrap();
        assert!(sink.sync());
        sink.write("result".to_string(), true);
        assert!(sink.sync());
        update(None);
        sink.write("done".to_string(), true);
        assert!(sink.sync());
        assert_eq!(
            *buf.lock().unwrap(),
            b"begin\n\x1b[?2004hdraft 4999\r\x1b[2Kresult\ndraft 4999\r\x1b[2K\x1b[?2004ldone\n"
        );
        assert!(sink.idle());
    }

    #[test]
    fn shutdown_joins_a_drained_worker_and_detaches_a_stalled_writer() {
        struct Writer {
            started: mpsc::Sender<()>,
            release: mpsc::Receiver<()>,
            done: mpsc::Sender<()>,
        }
        impl Write for Writer {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
                self.started.send(()).unwrap();
                self.release.recv_timeout(Duration::from_secs(5)).unwrap();
                Ok(bytes.len())
            }
            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }
        impl Drop for Writer {
            fn drop(&mut self) {
                let _ = self.done.send(());
            }
        }
        for (stalled, watch) in [(false, false), (true, false), (true, true)] {
            let (start, started) = mpsc::channel();
            let (release, wait) = mpsc::channel();
            let (end, done) = mpsc::channel();
            let mut sink = Sink::new(Writer {
                started: start,
                release: wait,
                done: end,
            });
            sink.write("last frame".into(), true);
            started.recv_timeout(Duration::from_secs(5)).unwrap();
            assert!(!sink.idle());
            if stalled {
                let stopped = Arc::new(AtomicBool::new(true));
                if watch {
                    sink.watch_cancel(&stopped);
                    assert!(sink.cancelled());
                    assert!(!sink.sync());
                } else {
                    let clock =
                        crate::runtime::Clock::new(crate::runtime::Limits::new(60, 128), stopped);
                    assert!(!sink.acknowledge(Some(&clock)));
                }
                assert!(sink.broken.load(Ordering::Acquire));
                assert!(!sink.idle());
                assert!(!sink.sync());
                drop(sink);
                release.send(()).unwrap();
                done.recv_timeout(Duration::from_secs(5)).unwrap();
            } else {
                release.send(()).unwrap();
                assert!(sink.sync());
                assert!(sink.idle());
                drop(sink);
                done.try_recv().unwrap();
            }
        }
    }

    #[test]
    fn no_failed_or_oversized_submission_is_reported_as_delivered() {
        struct Closed;
        impl Write for Closed {
            fn write(&mut self, _: &[u8]) -> io::Result<usize> {
                Err(io::ErrorKind::BrokenPipe.into())
            }
            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }
        let sink = Sink::new(Closed);
        sink.write("hello".into(), true);
        assert!(!sink.sync());
        let sink = Sink::new(io::sink());
        sink.write("z".repeat(CAPACITY), false);
        assert!(!sink.sync());
        assert!(!sink.idle());
    }
}
