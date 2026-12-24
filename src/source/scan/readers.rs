//! Opt-in bounded read-ahead for sibling files. Workers can only read
//! prevalidated names beneath a previously opened directory. One controller
//! consumes in lexical order, hashes bytes and owns every match and limit.
use super::*;
use cap_std::fs::File;
use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc::{Receiver, SyncSender, sync_channel},
    },
    thread::{Builder, JoinHandle},
};

const PER_READER: usize = 8;
const SMALL: usize = 8192;
pub(super) const MAX_WORKERS: u8 = 4;

pub(super) enum Body {
    // The name and open handle have passed the full post-read check.
    Small(Vec<u8>),
    // Do not queue arbitrarily large payloads. Return the open, pinned
    // handle and its metadata to the normal streaming path.
    Stream(File),
}

struct Job {
    dir: Arc<Dir>,
    paths: Vec<String>,
}
struct Item {
    path: String,
    meta: Metadata,
    body: Body,
}

fn fetch(job: Job, clock: &Clock, stop: &AtomicBool) -> Result<Vec<Item>> {
    let mut replies = Vec::with_capacity(job.paths.len());
    for path in job.paths {
        clock.guard()?;
        if stop.load(Ordering::Acquire) {
            return Err(Problem::new(Status::Cancelled, "Reader stopped."));
        }
        let name = leaf(&path);
        let (mut file, meta) = checked_leaf(&job.dir, name, MAX_FILE)?;
        let body = if meta.len() <= SMALL as u64 {
            let bytes = checked_read(&job.dir, name, MAX_FILE, &mut file, &meta, |f, length| {
                read_bytes(f, length).map_err(|e| Problem::io("Cannot read source page", e))
            })?;
            Body::Small(bytes)
        } else {
            Body::Stream(file)
        };
        replies.push(Item { path, meta, body });
    }
    Ok(replies)
}

fn leaf(path: &str) -> &str {
    path.rsplit('/').next().expect("validated path")
}

struct Worker {
    // At most one outstanding job and one result per helper, including
    // when the controller returns early or a sibling encounters an error.
    tasks: Option<SyncSender<Job>>,
    replies: Receiver<Result<Vec<Item>>>,
    thread: Option<JoinHandle<()>>,
}

fn stopped() -> Problem {
    Problem::blocked("An input worker stopped. No search results were released.")
}

pub(super) struct Readers {
    count: usize,
    helpers: Vec<Worker>,
    stop: Arc<AtomicBool>,
    pub(super) queued: usize,
}

impl Readers {
    pub(super) fn new(count: u8) -> Self {
        Self {
            count: count.into(),
            helpers: Vec::new(),
            stop: Arc::new(AtomicBool::new(false)),
            queued: 0,
        }
    }

    pub(super) fn batch(&self) -> usize {
        self.count * PER_READER
    }

    fn start(&mut self, clock: &Clock) -> Result<()> {
        if self.count < 2 || self.count > usize::from(MAX_WORKERS) {
            return Err(stopped());
        }
        while self.helpers.len() + 1 < self.count {
            let clock = clock.clone();
            let stop = self.stop.clone();
            let (tasks, recv) = sync_channel(1);
            let (send, replies) = sync_channel(1);
            let thread = Builder::new()
                .name("bolt-read".into())
                .stack_size(512 * 1024)
                .spawn(move || {
                    while let Ok(job) = recv.recv() {
                        if send.send(fetch(job, &clock, &stop)).is_err() {
                            break;
                        }
                    }
                })
                .map_err(|e| Problem::io("Cannot start input worker", e))?;
            self.helpers.push(Worker {
                tasks: Some(tasks),
                replies,
                thread: Some(thread),
            });
        }
        Ok(())
    }

    fn load(&mut self, dir: &Dir, paths: Vec<String>, clock: &Clock) -> Result<Vec<Item>> {
        clock.guard()?;
        self.start(clock)?;
        let dir = Arc::new(
            dir.try_clone()
                .map_err(|e| Problem::io("Cannot pin directory", e))?,
        );
        let count = paths.len();
        let mut paths = paths.into_iter();
        let mut left = self.count;
        for worker in &self.helpers {
            let n = paths.len().div_ceil(left);
            let job = Job {
                dir: dir.clone(),
                paths: paths.by_ref().take(n).collect(),
            };
            worker
                .tasks
                .as_ref()
                .ok_or_else(stopped)?
                .send(job)
                .map_err(|_| stopped())?;
            left -= 1;
        }
        let tail = fetch(
            Job {
                dir,
                paths: paths.collect(),
            },
            clock,
            &self.stop,
        );
        let mut result = Vec::with_capacity(count);
        for worker in &self.helpers {
            result.extend(worker.replies.recv().map_err(|_| stopped())??);
        }
        result.extend(tail?);
        if result.len() != count {
            return Err(stopped());
        }
        self.queued += count;
        Ok(result)
    }
}

impl Drop for Readers {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Release);
        for worker in &mut self.helpers {
            worker.tasks.take();
        }
        for worker in &mut self.helpers {
            if let Some(thread) = worker.thread.take() {
                let _ = thread.join();
            }
        }
    }
}

impl Scan<'_> {
    pub(super) fn read_siblings(&mut self, dir: &Dir, paths: Vec<String>) -> Result<()> {
        let readers = self.readers.as_mut().ok_or_else(stopped)?;
        // Reserve the largest possible eager read first. Larger inputs
        // only hold a descriptor. Near the 4 GiB limit consume one at a time.
        if paths.len() < readers.count * 2 || self.bytes + (paths.len() * SMALL) as u64 > MAX_TOTAL
        {
            for path in paths {
                self.file(dir, leaf(&path), &path)?;
            }
            return Ok(());
        }
        if paths.len() > readers.batch() || self.sealed.is_some() || self.output.is_some() {
            return Err(stopped());
        }
        let items = readers.load(dir, paths, self.clock)?;
        let declared = items.iter().map(|i| i.meta.len()).sum::<u64>();
        if declared + self.bytes > MAX_TOTAL {
            return Err(Problem::exhausted("Read-only selection exceeds 4 GiB."));
        }
        for item in items {
            self.clock.guard()?;
            self.consume(dir, leaf(&item.path), &item.path, item.meta, item.body)?;
        }
        Ok(())
    }
}
