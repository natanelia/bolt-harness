//! A slow terminal cannot own the dispatch or cancellation thread.
//! Enqueue at most a fixed number of bounded frames. Plans are acknowledged
//! before work starts. A stalled receiver gets a finite flush window.
use std::{
    io::{self, Write},
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicUsize, Ordering},
        mpsc::{self, SyncSender},
    },
    thread,
    time::Duration,
};

const CAPACITY: usize = 256 * 1024;
const CONTROL: usize = 96 * 1024;
enum Message {
    Text(String),
    Barrier(SyncSender<()>),
}
pub struct Sink {
    pending: Arc<AtomicUsize>,
    tx: SyncSender<Message>,
    broken: Arc<AtomicBool>,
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
        Self::new(io::stdout())
    }
    fn new(mut out: impl Write + Send + 'static) -> Self {
        let (tx, rx) = mpsc::sync_channel(32);
        let pending = Arc::new(AtomicUsize::new(0));
        let broken = Arc::new(AtomicBool::new(false));
        let count = pending.clone();
        let fail = broken.clone();
        let worker = thread::Builder::new()
            .name("bh-output".into())
            .stack_size(192 * 1024)
            .spawn(move || {
                for msg in rx {
                    match msg {
                        Message::Text(text) => {
                            let result = out.write_all(text.as_bytes()).and_then(|_| out.flush());
                            count.fetch_sub(text.len(), Ordering::Release);
                            if result.is_err() {
                                fail.store(true, Ordering::Release);
                                break;
                            }
                        }
                        Message::Barrier(done) => {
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
            pending,
            broken,
        }
    }
    pub fn write(&self, text: &str, control: bool) {
        let bytes = text.len() + 1;
        let cap = if control {
            CAPACITY
        } else {
            CAPACITY - CONTROL
        };
        if self.broken.load(Ordering::Acquire) {
            return;
        }
        // One foreground producer. The writer can only lower the count.
        if self.pending.load(Ordering::Acquire).saturating_add(bytes) > cap {
            self.broken.store(true, Ordering::Release);
            return;
        }
        self.pending.fetch_add(bytes, Ordering::AcqRel);
        if self
            .tx
            .try_send(Message::Text(format!("{text}\n")))
            .is_err()
        {
            self.pending.fetch_sub(bytes, Ordering::Release);
            self.broken.store(true, Ordering::Release);
        }
    }
    pub fn sync(&self) -> bool {
        if self.broken.load(Ordering::Acquire) {
            return false;
        }
        let (tx, rx) = mpsc::sync_channel(1);
        let ok = self.tx.try_send(Message::Barrier(tx)).is_ok()
            && rx.recv_timeout(Duration::from_millis(1250)).is_ok();
        if !ok {
            self.broken.store(true, Ordering::Release)
        }
        ok
    }
}

#[cfg(test)]
mod tests {
    use super::*;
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
        sink.write("hello", true);
        assert!(!sink.sync());
        let sink = Sink::new(io::sink());
        sink.write(&"z".repeat(CAPACITY), false);
        assert!(!sink.sync());
    }
}
