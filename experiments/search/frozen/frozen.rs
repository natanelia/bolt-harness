//! Test-only Linux experiment. Only the benchmark's private synthetic trees
//! are eligible. Nothing here can produce a live cursor, pin or edit handle.
use super::*;
use std::{
    cell::{Cell, RefCell},
    fs::File,
    io::{BufReader, BufWriter, Write},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::Instant,
};

const MAX_FILES: usize = 8192;
const MAX_BYTES: u64 = 5 * 1024 * 1024;
const RECORD: usize = 6;

fn refused() -> Problem {
    Problem::blocked("Ineligible selection or corrupt capture.")
}

fn spool_io(e: std::io::Error) -> Problem {
    Problem::io("Temporary lab storage failed", e)
}

// Digest the exact bytes that pass through the I/O buffer, once per block.
// On a short write, count only what the file accepted.
struct Body<T> {
    inner: T,
    hash: blake3::Hasher,
}

impl<T> Body<T> {
    fn new(inner: T) -> Self {
        Self {
            inner,
            hash: blake3::Hasher::new(),
        }
    }
}

impl Write for Body<File> {
    fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
        let n = self.inner.write(data)?;
        self.hash.update(&data[..n]);
        Ok(n)
    }

    fn flush(&mut self) -> std::io::Result<()> {
        self.inner.flush()
    }
}

impl Read for Body<&mut File> {
    fn read(&mut self, data: &mut [u8]) -> std::io::Result<usize> {
        let n = self.inner.read(data)?;
        self.hash.update(&data[..n]);
        Ok(n)
    }
}

pub(super) struct Capture {
    out: Box<BufWriter<Body<File>>>,
    size: u64,
    rows: usize,
}

impl Capture {
    fn new() -> Result<Self> {
        let file = tempfile::tempfile().map_err(spool_io)?;
        Ok(Self {
            out: Box::new(BufWriter::with_capacity(PAGE, Body::new(file))),
            size: 0,
            rows: 0,
        })
    }

    pub(super) fn record(&mut self, name: &str, buf: &[u8], bytes: u64) -> Result<()> {
        // Keep one complete screened page per entry. Larger leaves and
        // subdirectories are outside this experiment, including near misses.
        if self.rows >= MAX_FILES
            || bytes > PAGE as u64
            || name.is_empty()
            || name.len() > 255
            || name.contains('/')
            || buf.len() < bytes as usize
        {
            return Err(refused());
        }
        let length = self.size + (RECORD + name.len()) as u64 + bytes;
        if length > MAX_BYTES {
            return Err(Problem::exhausted("Synthetic capture exceeds 5 MiB."));
        }
        let mut header = [0; RECORD];
        header[..2].copy_from_slice(&(name.len() as u16).to_le_bytes());
        header[2..].copy_from_slice(&(bytes as u32).to_le_bytes());
        self.out.write_all(&header).map_err(spool_io)?;
        self.out.write_all(name.as_bytes()).map_err(spool_io)?;
        self.out
            .write_all(&buf[..bytes as usize])
            .map_err(spool_io)?;
        self.size = length;
        self.rows += 1;
        Ok(())
    }

    fn close(self, files: usize) -> Result<Store> {
        let body = self
            .out
            .into_inner()
            .map_err(|e| spool_io(e.into_error()))?;
        if self.rows != files || body.hash.count() != self.size || files == 0 {
            return Err(refused());
        }
        Ok(Store {
            file: body.inner,
            size: self.size,
            seal: body.hash.finalize(),
        })
    }
}

struct Store {
    file: File,
    size: u64,
    seal: blake3::Hash,
}

impl Store {
    fn start(&mut self) -> Result<Body<&mut File>> {
        if self.file.metadata().map_err(spool_io)?.len() != self.size {
            return Err(refused());
        }
        self.file.rewind().map_err(spool_io)?;
        Ok(Body::new(&mut self.file))
    }

    fn confirm(&mut self, job: &Job) -> Result<()> {
        // Charge a complete readback before the first answer.
        let mut page = vec![0u8; PAGE];
        let limit = self.size;
        let mut reader = self.start()?;
        while reader.hash.count() < limit {
            job.clock.guard()?;
            if reader.read(&mut page).map_err(spool_io)? == 0 {
                return Err(refused());
            }
        }
        let hash = reader.hash;
        if hash.count() != self.size || hash.finalize() != self.seal {
            return Err(refused());
        }
        Ok(())
    }

    fn search(
        &mut self,
        job: &Job,
        patterns: &mut [Pattern<'_>],
        files: usize,
        size: u64,
    ) -> Result<()> {
        let mut reader = BufReader::with_capacity(PAGE, self.start()?);
        let mut header = [0; RECORD];
        let mut name = [0; 255];
        let mut page = vec![0; PAGE];
        let mut total = 0;
        for _ in 0..files {
            job.clock.guard()?;
            reader.read_exact(&mut header).map_err(spool_io)?;
            let n = u16::from_le_bytes(header[..2].try_into().unwrap()) as usize;
            let count = u32::from_le_bytes(header[2..].try_into().unwrap()) as usize;
            if n == 0 || n > name.len() || count > PAGE {
                return Err(refused());
            }
            reader.read_exact(&mut name[..n]).map_err(spool_io)?;
            reader.read_exact(&mut page[..count]).map_err(spool_io)?;
            let path = std::str::from_utf8(&name[..n]).map_err(|_| refused())?;
            let text = source_text(&page[..count], true)?;
            total += count as u64;
            for pattern in &mut *patterns {
                pattern.next = 0;
                pattern.scan(path, 0, 1, text, count);
            }
        }
        if total != size || reader.read(&mut header[..1]).map_err(spool_io)? != 0 {
            return Err(refused());
        }
        let hash = reader.into_inner().hash;
        // No provisional matches leave this function until every byte agrees.
        if hash.count() != self.size || hash.finalize() != self.seal {
            return Err(refused());
        }
        Ok(())
    }
}

// The synthetic trial holds one principal in one process. The borrowed Job
// cannot be persisted or rebound, and no user-facing operation accepts it.
struct Job {
    base: PathBuf,
    object: String,
    clock: Clock,
    cancel: Arc<AtomicBool>,
    initial: Approval,
    approved: RefCell<Approval>,
    retained: Cell<bool>,
    policy: Option<String>,
    walks: Cell<usize>,
}

impl Job {
    fn new(base: &Path, retention: bool) -> Result<Self> {
        use crate::runtime::Limits;
        let mut grant = Approval::default();
        grant.add("context", ".")?;
        let cancel = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(18, 1024), Arc::clone(&cancel));
        clock
            .limits
            .permit(Some(base), &[crate::policy::Right::Read])?;
        let (base, dir) = root(base)?;
        let object = identity(&dir.dir_metadata().map_err(spool_io)?);
        Ok(Self {
            base,
            object,
            policy: clock.limits.policy_id.clone(),
            clock,
            cancel,
            initial: grant.clone(),
            approved: RefCell::new(grant),
            retained: Cell::new(retention),
            walks: Cell::new(0),
        })
    }

    fn gate(&self, retaining: bool) -> Result<()> {
        self.clock.guard()?;
        if self.cancel.load(Ordering::SeqCst)
            || (retaining && !self.retained.get())
            || *self.approved.borrow() != self.initial
            || self.clock.limits.policy_id != self.policy
        {
            return Err(refused());
        }
        self.clock
            .limits
            .permit(Some(&self.base), &[crate::policy::Right::Read])?;
        let (base, dir) = root(&self.base)?;
        if base != self.base || self.object != identity(&dir.dir_metadata().map_err(spool_io)?) {
            return Err(refused());
        }
        self.clock.guard()
    }

    fn walk(&self, scan: &mut Scan<'_>) -> Result<String> {
        self.walks.set(self.walks.get() + 1);
        scan.pass(&self.base, ".", true)
    }
}

struct Frozen<'a> {
    job: &'a Job,
    revision: String,
    files: usize,
    bytes: u64,
    store: Option<Store>,
}

struct AnswerSet {
    revision: String,
    files: usize,
    bytes: u64,
    historical: bool,
    results: Vec<Value>,
}

fn render(
    scan: Scan<'_>,
    revision: String,
    files: usize,
    bytes: u64,
    historical: bool,
) -> AnswerSet {
    let results = scan
        .patterns
        .into_iter()
        .map(|p| {
            let truncated = p.matches > p.hits.len() as u64;
            json!({"query":p.query, "matches":p.matches, "hits":p.hits, "truncated":truncated})
        })
        .collect();
    AnswerSet {
        revision,
        files,
        bytes,
        historical,
        results,
    }
}

fn observe<'a>(
    job: &'a Job,
    queries: &[String],
    previous: Option<&str>,
    retention: bool,
    after_first_walk: impl FnOnce(),
) -> Result<(AnswerSet, Option<Frozen<'a>>)> {
    if retention && previous.is_some() {
        return Err(refused());
    }
    job.gate(retention)?;
    let mut scan = scanner(&job.clock, queries, None)?;
    scan.globs = Globs::new(&job.initial.globs)?;
    if retention {
        scan.capture = Some(Capture::new()?);
    }
    let first = job.walk(&mut scan)?;
    let (files, bytes) = (scan.files, scan.bytes);
    if files == 0 || scan.omitted != 0 || files > MAX_FILES || scan.entries != files {
        return Err(refused());
    }
    let capture = scan.capture.take();
    after_first_walk();
    if previous != Some(&first) {
        job.gate(retention)?;
        scan.verify = true;
        if job.walk(&mut scan)? != first {
            return Err(Problem::stale("The live tree changed."));
        }
    }
    let frozen = if let Some(builder) = capture {
        let mut store = builder.close(files)?;
        store.confirm(job)?;
        Some(Frozen {
            job,
            revision: first.clone(),
            files,
            bytes,
            store: Some(store),
        })
    } else {
        None
    };
    let answer = render(scan, first, files, bytes, retention);
    job.gate(retention)?;
    Ok((answer, frozen))
}

impl Frozen<'_> {
    fn read(&mut self, revision: &str, queries: &[String]) -> Result<AnswerSet> {
        // Consume the private store on any failed read, input or grant.
        let mut store = self.store.take().ok_or_else(refused)?;
        self.job.gate(true)?;
        if self.revision != revision {
            return Err(refused());
        }
        let mut scan = scanner(&self.job.clock, queries, None)?;
        store.search(self.job, &mut scan.patterns, self.files, self.bytes)?;
        let answer = render(scan, self.revision.clone(), self.files, self.bytes, true);
        self.job.gate(true)?;
        self.store = Some(store);
        Ok(answer)
    }
}

// The driver supplies only generated fixtures. No project path, tool, user
// question or source content is accepted through a CLI interface.
#[test]
#[ignore = "use frozen_bench.py to create the synthetic project and measure all arms"]
fn experiment() {
    use std::{env, hint::black_box};
    let arm = env::var("BOLT_LAB_ARM").unwrap();
    assert!(matches!(arm.as_str(), "frozen" | "live" | "grouped"));
    let expected: usize = env::var("BOLT_LAB_SIZE").unwrap().parse().unwrap();
    assert!(matches!(expected, 64 | 1024 | 8192));
    let grouped = arm == "grouped";
    let historical = arm == "frozen";
    let queries = [
        "value00000001",
        "value00065536",
        "value00032769",
        "value_absent",
    ]
    .map(String::from);
    let base = env::current_dir().unwrap();
    assert_eq!(base.file_name().unwrap(), "project");
    let start = Instant::now();
    let job = Job::new(&base, historical).unwrap();
    let mut ready = vec![];
    let mut results = vec![];
    let (first, mut frozen) = observe(
        &job,
        if grouped { &queries } else { &queries[..1] },
        None,
        historical,
        || {},
    )
    .unwrap();
    assert_eq!(first.files, expected);
    assert_eq!(first.bytes, 4 << 20);
    assert_eq!(first.historical, historical);
    let archive = frozen
        .as_ref()
        .map_or(0, |f| f.store.as_ref().unwrap().size);
    let revision = first.revision;
    black_box(serde_json::to_vec(&first.results).unwrap());
    results.extend(first.results);
    ready.resize(results.len(), start.elapsed().as_nanos());
    if !grouped {
        for q in &queries[1..] {
            let qs = std::slice::from_ref(q);
            let later = if let Some(snapshot) = frozen.as_mut() {
                snapshot.read(&revision, qs).unwrap()
            } else {
                observe(&job, qs, Some(&revision), false, || {}).unwrap().0
            };
            assert_eq!(later.historical, historical);
            assert_eq!(later.revision, revision);
            assert_eq!(later.files, first.files);
            assert_eq!(later.bytes, first.bytes);
            black_box(serde_json::to_vec(&later.results).unwrap());
            results.extend(later.results);
            ready.push(start.elapsed().as_nanos());
        }
    }
    let walks = job.walks.get();
    drop(frozen);
    drop(job);
    let finish = start.elapsed().as_nanos();
    let status = fs::read_to_string("/proc/self/status").unwrap();
    let rss: u64 = status
        .lines()
        .find_map(|line| line.strip_prefix("VmHWM:"))
        .unwrap()
        .split_whitespace()
        .next()
        .unwrap()
        .parse()
        .unwrap();
    println!(
        "BOLT-LAB {}",
        json!({
            "arm":arm,"revision":revision,"files":first.files,"bytes":first.bytes,
            "results":results,"walks":walks,"archive_bytes":archive,"ready_ns":ready,
            "finish_ns":finish,"rss_kib":rss
        })
    );
}

fn frozen(job: &Job) -> Frozen<'_> {
    observe(job, &["caller".into()], None, true, || {})
        .unwrap()
        .1
        .unwrap()
}

#[test]
fn history_keeps_its_scope_and_live_checks_reopen_absence() {
    let root = tempfile::tempdir().unwrap();
    let base = root.path();
    fs::write(base.join("a.py"), "π = 'ababa'\r\nx = 'tag'").unwrap();
    fs::write(base.join("b.ts"), "tag and another tag\n").unwrap();
    fs::write(base.join("empty.js"), "").unwrap();
    let job = Job::new(base, true).unwrap();
    let queries = ["caller", "tag", "aba", "gta"].map(String::from);
    let (before, store) = observe(&job, &queries, None, true, || {}).unwrap();
    let mut pack = store.unwrap();
    assert_eq!(job.walks.get(), 2);
    let old = pack.read(&before.revision, &queries).unwrap();
    assert_eq!(before.results, old.results);
    assert!(old.historical && before.historical);
    assert_eq!(old.results[0]["matches"], 0);
    assert_eq!(old.results[1]["matches"], 3);
    assert_eq!(old.results[2]["matches"], 1);
    assert_eq!(old.results[3]["matches"], 0);
    fs::write(base.join("new.py"), "caller()").unwrap();
    fs::write(base.join("a.py"), "caller()").unwrap();
    fs::remove_file(base.join("b.ts")).unwrap();
    let later = pack.read(&before.revision, &queries).unwrap();
    assert!(later.historical);
    assert_eq!(later.results, before.results);
    assert_eq!(job.walks.get(), 2);
    let new = observe(&job, &queries, Some(&before.revision), false, || {})
        .unwrap()
        .0;
    assert_eq!(job.walks.get(), 4);
    assert!(!new.historical);
    assert_ne!(before.revision, new.revision);
    assert_eq!(new.results[0]["matches"], 2);
    assert!(pack.read(&new.revision, &queries).is_err());
    assert!(pack.store.is_none());
}

#[test]
fn capture_fails_closed_for_churn_including_a_nonmatch() {
    let root = tempfile::tempdir().unwrap();
    let base = root.path();
    let file = base.join("a.py");
    fs::write(&file, "stable").unwrap();
    let query = ["none".to_owned()];
    for kind in 0..5 {
        let job = Job::new(base, true).unwrap();
        let ret = observe(&job, &query, None, true, || match kind {
            0 => fs::write(&file, "changed").unwrap(),
            1 => {
                fs::rename(&file, root.path().join("b.py")).unwrap();
                fs::write(&file, "changed").unwrap();
            }
            2 => fs::write(base.join("unused.js"), "untouched").unwrap(),
            3 => job.retained.set(false),
            _ => job.cancel.store(true, Ordering::SeqCst),
        });
        assert!(ret.is_err(), "accepted a changed capture: {kind}");
    }
}

#[test]
fn invalid_store_rejected_even_when_first_hits_look_good() {
    use std::io::SeekFrom;
    let root = tempfile::tempdir().unwrap();
    let base = root.path();
    fs::write(base.join("a.py"), "one\n".repeat(16)).unwrap();
    fs::write(base.join("b.py"), "x".repeat(60)).unwrap();
    fs::write(base.join("c.py"), "data").unwrap();
    for kind in 0..8 {
        let job = Job::new(base, true).unwrap();
        let mut p = frozen(&job);
        let store = p.store.as_mut().unwrap();
        let f = &mut store.file;
        match kind {
            0 => f.set_len(store.size - 1).unwrap(),
            1 => f.set_len(store.size + 1).unwrap(),
            2 => {
                f.seek(SeekFrom::End(-1)).unwrap();
                f.write_all(b"!").unwrap();
            }
            3 => {
                f.rewind().unwrap();
                f.write_all(&[0xff; RECORD]).unwrap();
            }
            4 => job.cancel.store(true, Ordering::SeqCst),
            5 => job.approved.borrow_mut().add("glob", "*.py").unwrap(),
            6 => job.retained.set(false),
            _ => *job.approved.borrow_mut() = Approval::default(),
        }
        let id = p.revision.clone();
        let read = ["one".into()];
        assert!(
            p.read(&id, &read).is_err(),
            "accepted a damaged input or grant: {kind}"
        );
        assert!(p.store.is_none());
        assert!(p.read(&id, &read).is_err());
    }
}

#[test]
fn no_historical_capture_without_explicit_grant_or_capacity() {
    let root = tempfile::tempdir().unwrap();
    let base = root.path();
    let name = base.join("a.ts");
    let qs = ["first".into()];
    fs::write(&name, "first").unwrap();
    let job = Job::new(base, false).unwrap();
    assert!(observe(&job, &qs, None, true, || {}).is_err());
    assert_eq!(job.walks.get(), 0);
    let job = Job::new(base, true).unwrap();
    fs::write(&name, " \n".repeat((PAGE / 2) + 1)).unwrap();
    assert!(observe(&job, &qs, None, true, || {}).is_err());
    fs::write(&name, b"first\n\x00\xff").unwrap();
    assert!(observe(&job, &qs, None, true, || {}).is_err());
    fs::write(&name, "first").unwrap();
    fs::create_dir(base.join("nested")).unwrap();
    assert!(observe(&job, &qs, None, true, || {}).is_err());
    let mut writer = Capture::new().unwrap();
    writer.size = MAX_BYTES - RECORD as u64;
    assert!(writer.record("a.py", b"x", 1).is_err());
    assert_eq!(writer.out.get_ref().hash.count(), 0);
}
