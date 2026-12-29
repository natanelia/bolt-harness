//! Ordered parallel reads for an explicitly requested live root scan.
//! A sorted preflight admits each group. Workers never share descriptors
//! for individual files. Only the caller updates the revision and results.
use super::*;
use crate::runtime::{CONTROLLER_MIB, headroom_mib};
use crate::source::native::{Leaf, Stamp};
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::{
    sync::mpsc::{Receiver, SyncSender, sync_channel},
    thread,
};

pub(super) const WORKERS: usize = 4;
const WIDTH: usize = 96;
const MIN_ENTRIES: usize = 4096;
const EXTRA_MIB: u64 = 2;
const PAGES_PER_WORKER: usize = 2;
const STACK: usize = 128 * 1024;
type Entry = (std::ops::Range<u32>, bool);

// Match Scan::mark followed by the file size. The byte allowance includes
// the entire canonical header as well as the file data, path and mode.
const HEADER: usize = 1 + 8 + 8 + 8 + 4 + 8;

// A worker receives a slot only when this entire group fits. The
// controller receives a canonical hash input and, for a complete live
// walk, the stamps needed to bind a fresh open to the same objects.
fn reserve<'a>(
    dir: &Dir,
    clock: &Clock,
    names: &'a str,
    entries: &[Entry],
    verify: bool,
    folder: Option<&across::Folder<'_>>,
    leaves: &mut Vec<Leaf<'a>>,
) -> Result<bool> {
    leaves.clear();
    let mut available = PAGE;
    for (span, _) in entries {
        clock.guard()?;
        let name = &names[span.start as usize..span.end as usize];
        if name.contains('/')
            || valid_path_tail(name, 0).is_err()
            || (!verify && safe_text(name).is_err())
        {
            return Ok(false);
        }
        let Some(leaf) = Leaf::inspect(dir, name, PAGE) else {
            return Ok(false);
        };
        if let Some(scope) = folder {
            let m = &leaf.observed;
            scope.file_key((m.st_dev, m.st_ino))?;
        }
        let Some(next) = available.checked_sub(HEADER + name.len() + leaf.len()) else {
            return Ok(false);
        };
        available = next;
        leaves.push(leaf);
    }
    Ok(true)
}

struct Frame<'a> {
    data: Vec<u8>,
    patterns: Vec<Pattern<'a>>,
    stamps: Option<Vec<Stamp>>,
    bytes: u64,
}
impl<'a> Frame<'a> {
    fn new(patterns: &[Pattern<'a>]) -> Self {
        Self {
            data: Vec::with_capacity(PAGE + 1),
            patterns: patterns
                .iter()
                .map(|p| Pattern {
                    query: p.query,
                    finder: p.finder.clone(),
                    matches: 0,
                    next: 0,
                    hits: vec![],
                })
                .collect(),
            stamps: None,
            bytes: 0,
        }
    }

    fn read(&mut self, dir: &Dir, clock: &Clock, leaves: &[Leaf<'_>], verify: bool) -> Result<()> {
        self.data.clear();
        if let Some(stamps) = &mut self.stamps {
            stamps.clear();
        }
        self.bytes = 0;
        for p in &mut self.patterns {
            p.matches = 0;
            p.hits.clear();
        }
        for leaf in leaves {
            let name = leaf.name;
            let m = &leaf.observed;
            let frame = &mut self.data;
            frame.push(b'f');
            frame.extend_from_slice(&(name.len() as u64).to_le_bytes());
            frame.extend_from_slice(name.as_bytes());
            frame.extend_from_slice(&m.st_dev.to_le_bytes());
            frame.extend_from_slice(&m.st_ino.to_le_bytes());
            frame.extend_from_slice(&(m.st_mode & 0o7777).to_le_bytes());
            frame.extend_from_slice(&(leaf.len() as u64).to_le_bytes());
            let at = frame.len();
            frame.resize(at + leaf.len() + 1, 0);
            clock.guard()?;
            leaf.read_page(dir, clock, &mut frame[at..])?;
            frame.pop();
            let data = &frame[at..];
            self.bytes += data.len() as u64;
            if !verify {
                if let Some(stamps) = &mut self.stamps {
                    stamps.push(leaf.observed);
                }
                let text = source_text(data, true)?;
                Screen::default().page(text, data.len())?;
                for p in &mut self.patterns {
                    p.next = 0;
                    p.scan(name, 0, 1, text, text.len());
                }
            }
        }
        Ok(())
    }

    fn commit(&mut self, scan: &mut Scan<'_>, count: usize) {
        if !scan.navigation {
            scan.tree.update(&self.data);
        }
        scan.files += count;
        scan.bytes += self.bytes;
        for (to, from) in scan.patterns.iter_mut().zip(&mut self.patterns) {
            to.matches += from.matches;
            to.hits
                .extend(from.hits.drain(..).take(HITS - to.hits.len()));
        }
    }
}

type Reply<'p> = Result<Option<Frame<'p>>>;
struct Lane<'p> {
    recycle: SyncSender<Frame<'p>>,
    done: Receiver<Reply<'p>>,
}

fn interrupted<T>(_: T) -> Problem {
    Problem::blocked("Incomplete source batch.")
}

struct Plan<'a> {
    dir: &'a Dir,
    clock: &'a Clock,
    names: &'a str,
    entries: &'a [Entry],
    folder: Option<&'a across::Folder<'a>>,
    verify: bool,
}

impl Plan<'_> {
    // The permit follows sorted groups, never arbitrary worker completion
    // order. Only a successful preflight can pass it to the next worker.
    // Dropping a sender during fallback or cancellation breaks the ring.
    fn run<'p>(
        &self,
        first: usize,
        permit: Receiver<()>,
        advance: SyncSender<()>,
        pending: Receiver<Frame<'p>>,
        publish: SyncSender<Reply<'p>>,
    ) {
        let mut leaves = Vec::with_capacity(WIDTH);
        let count = self.entries.len().div_ceil(WIDTH);
        for (i, chunk) in self
            .entries
            .chunks(WIDTH)
            .enumerate()
            .skip(first)
            .step_by(WORKERS)
        {
            let status = reserve(
                self.dir,
                self.clock,
                self.names,
                chunk,
                self.verify,
                self.folder,
                &mut leaves,
            );
            if permit.recv().is_err() {
                break;
            }
            if !matches!(status, Ok(true)) {
                let _ = publish.send(status.map(|_| None));
                break;
            }
            let Ok(mut frame) = pending.recv() else {
                break;
            };
            if i + 1 < count && advance.send(()).is_err() {
                break;
            }
            let result = frame
                .read(self.dir, self.clock, &leaves, self.verify)
                .map(|()| Some(frame));
            let stop = result.is_err();
            if publish.send(result).is_err() || stop {
                break;
            }
        }
    }

    fn execute(&self, scan: &mut Scan<'_>) -> Result<usize> {
        thread::scope(|scope| {
            let mut lanes = Vec::with_capacity(WORKERS);
            let mut gates: Vec<_> = (0..WORKERS)
                .map(|_| {
                    let (signal, wait) = sync_channel(1);
                    (signal, Some(wait))
                })
                .collect();
            for first in 0..WORKERS {
                self.clock.guard()?;
                let permit = gates[first].1.take().unwrap();
                let advance = gates[(first + 1) % WORKERS].0.clone();
                let (recycle, pending) = sync_channel(PAGES_PER_WORKER);
                let (publish, done) = sync_channel(PAGES_PER_WORKER);
                for _ in 0..PAGES_PER_WORKER {
                    let mut frame = Frame::new(if self.verify { &[] } else { &scan.patterns });
                    if scan.ordered.is_some() {
                        frame.stamps = Some(Vec::with_capacity(WIDTH));
                    }
                    recycle.send(frame).map_err(interrupted)?;
                }
                // No content is read until the controller has all workers.
                let worker = thread::Builder::new()
                    .stack_size(STACK)
                    .spawn_scoped(scope, move || {
                        self.run(first, permit, advance, pending, publish)
                    });
                if worker.is_err() {
                    return Ok(0);
                }
                lanes.push(Lane { recycle, done });
            }
            gates[0].0.send(()).map_err(interrupted)?;
            drop(gates);
            let start = scan.files;
            for (i, chunk) in self.entries.chunks(WIDTH).enumerate() {
                let lane = &lanes[i % WORKERS];
                let Some(mut frame) = lane.done.recv().map_err(interrupted)?? else {
                    break;
                };
                self.clock.guard()?;
                frame.commit(scan, chunk.len());
                if let Some(order) = &mut scan.ordered {
                    order.prefixes.push(scan.tree.clone());
                    order
                        .stamps
                        .extend_from_slice(frame.stamps.as_deref().ok_or_else(stale_source)?);
                }
                let _ = lane.recycle.send(frame);
            }
            Ok(scan.files - start)
        })
    }
}

fn capacity(clock: &Clock, available: Option<u64>, cpus: usize) -> bool {
    let needed = CONTROLLER_MIB + EXTRA_MIB;
    clock.limits.pool_mib.is_none()
        && clock.limits.memory_mib >= needed
        && available.is_some_and(|mib| mib >= needed)
        && cpus >= WORKERS
}

// The first walk already established the byte order, aliases and selection.
// Keep offsets only for complete flat live walks. A new listing must match
// every selected name and boundary in enumeration order, plus omissions.
// Otherwise discard the order and run the ordinary independent walk.
pub(super) struct Ordered {
    names: String,
    entries: Vec<Entry>,
    lengths: Vec<u8>,
    omitted: usize,
    prefixes: Vec<Sha256>,
    stamps: Vec<Stamp>,
}

impl Ordered {
    pub(super) fn start(scan: &Scan<'_>, prefix: &str, entries: &[Entry]) -> Option<Self> {
        if scan.navigation
            || scan.verify
            || scan.parallel.is_none()
            || !scan.input.live()
            || prefix != "."
            || entries.len() < MIN_ENTRIES
        {
            return None;
        }
        let mut lengths = Vec::with_capacity(entries.len());
        for (span, dir) in entries {
            if *dir {
                return None;
            }
            lengths.push(span.len().try_into().ok()?);
        }
        Some(Self {
            names: String::new(),
            entries: Vec::new(),
            lengths,
            omitted: scan.omitted,
            prefixes: vec![],
            stamps: vec![],
        })
    }

    pub(super) fn finish(&mut self, names: String, entries: Vec<Entry>) {
        self.names = names;
        self.entries = entries;
    }

    fn check(&self, dir: &Dir, clock: &Clock) -> Result<u64> {
        clock.guard()?;
        let groups = self.entries.len().div_ceil(WIDTH);
        if self.prefixes.len() != groups + 1 || self.stamps.len() != self.entries.len() {
            return Err(stale_source());
        }
        // The controller is one of the readers. Only assignment is
        // shared. Scope exit joins every reader before releasing results.
        let next = AtomicUsize::new(0);
        let read = || {
            let mut frame = Frame::new(&[]);
            let mut bytes = 0;
            let mut leaves = Vec::with_capacity(WIDTH);
            loop {
                let i = next.fetch_add(1, Relaxed);
                if i >= groups {
                    break;
                }
                let start = i * WIDTH;
                for ((span, _), &observed) in self.entries[start..]
                    .iter()
                    .zip(&self.stamps[start..])
                    .take(WIDTH)
                {
                    let name = &self.names[span.start as usize..span.end as usize];
                    leaves.push(Leaf { name, observed });
                }
                // Each fresh group must advance its own exact incoming
                // SHA-256 state to the expected prefix digest. This lets
                // any worker finish first without changing the v1 revision.
                let result = frame.read(dir, clock, &leaves, true).and_then(|()| {
                    let mut fresh = self.prefixes[i].clone();
                    fresh.update(&frame.data);
                    if fresh.finalize() != self.prefixes[i + 1].clone().finalize() {
                        return Err(stale_source());
                    }
                    Ok(())
                });
                if let Err(e) = result {
                    next.store(groups, Relaxed);
                    return Err(e);
                }
                leaves.clear();
                bytes += frame.bytes;
            }
            Ok(bytes)
        };
        thread::scope(|scope| {
            let mut workers = Vec::with_capacity(WORKERS - 1);
            for _ in 1..WORKERS {
                clock.guard()?;
                let Ok(worker) = thread::Builder::new()
                    .stack_size(STACK)
                    .spawn_scoped(scope, read)
                else {
                    next.store(groups, Relaxed);
                    return Err(Problem::blocked(
                        "Could not start all recheck readers. Retry without --parallel.",
                    ));
                };
                workers.push(worker);
            }
            let mut bytes = read()?;
            for worker in workers {
                bytes += worker.join().map_err(interrupted)??;
            }
            Ok(bytes)
        })
    }

    fn matches(
        &self,
        dir: &Dir,
        listing: &mut Listing,
        clock: &Clock,
        globs: &Globs,
    ) -> Result<bool> {
        let filter = globs.directory(".");
        let mut omitted = 0;
        let mut index = 0usize;
        let mut at = 0;
        let mut same = true;
        listing.read(dir, |name, kind| {
            if (index + omitted).is_multiple_of(128usize) {
                clock.guard()?;
            }
            if index + omitted >= MAX_ENTRIES {
                return Err(Problem::exhausted(
                    "Source selection exceeds 250,000 entries.",
                ));
            }
            if kind == Kind::Omitted
                || (self.omitted != 0
                    && kind == Kind::File
                    && (!selection::code(name) || !filter.includes(name)))
            {
                omitted += 1;
                return Ok(());
            }
            same = same
                && kind == Kind::File
                && self
                    .lengths
                    .get(index)
                    .is_some_and(|&n| n as usize == name.len())
                && self.names.as_bytes().get(at..at + name.len()) == Some(name.as_bytes());
            at += name.len();
            index += 1;
            Ok(())
        })?;
        Ok(
            same && index == self.entries.len()
                && at == self.names.len()
                && omitted == self.omitted,
        )
    }
}

impl Scan<'_> {
    pub(super) fn revisit(&mut self, dir: &Dir) -> Result<bool> {
        let Some(order) = self.ordered.take() else {
            return Ok(false);
        };
        if !capacity(
            self.clock,
            headroom_mib(),
            thread::available_parallelism().map_or(0, usize::from),
        ) || !order.matches(dir, &mut self.listing, self.clock, &self.globs)?
        {
            return Ok(false);
        }
        if self.tree.clone().finalize()
            != order
                .prefixes
                .first()
                .ok_or_else(stale_source)?
                .clone()
                .finalize()
        {
            return Err(stale_source());
        }
        self.bytes = order.check(dir, self.clock)?;
        self.files = order.entries.len();
        self.omitted = order.omitted;
        self.entries = self.files + self.omitted;
        // All transitions, including the tail, matched the newly opened files.
        self.tree = order.prefixes.last().ok_or_else(stale_source)?.clone();
        if let Some(counts) = &mut self.parallel {
            counts[1] = self.files;
        }
        Ok(true)
    }

    pub(super) fn batches(&mut self, dir: &Dir, names: &str, entries: &[Entry]) -> Result<usize> {
        // Charge the worst-case page for every group before dispatch.
        // The recheck retains only the listing, compact stamps and a
        // SHA-256 state per complete group. See the capacity test.
        let reserved = entries.len().div_ceil(WIDTH) * PAGE;
        // The folder path uses the same validated, sorted directory
        // entries and full content digest. Never skip a private overlay
        // or the identity check on a preselected source.
        let folder = match self.input {
            Input::Live => None,
            Input::Folder(scope) if scope.workers_allowed() => Some(&scope.folder),
            _ => return Ok(0),
        };
        if self.parallel.is_none()
            || entries.len() < MIN_ENTRIES
            || self.paths.is_some()
            || self.output.is_some()
            || (self.patterns.is_empty() && !(self.verify && folder.is_some()))
            || self.patterns.len() > 8
            || entries.iter().any(|(_, directory)| *directory)
            || self.bytes + reserved as u64 > MAX_TOTAL
            || !capacity(
                self.clock,
                headroom_mib(),
                thread::available_parallelism().map_or(0, usize::from),
            )
        {
            return Ok(0);
        }
        if let Some(order) = &mut self.ordered {
            order
                .prefixes
                .reserve_exact(entries.len().div_ceil(WIDTH) + 1);
            order.prefixes.push(self.tree.clone());
            order.stamps.reserve_exact(entries.len());
        }
        Plan {
            dir,
            clock: self.clock,
            names,
            entries,
            folder,
            verify: self.verify,
        }
        .execute(self)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    };

    fn fixture(project: &Path, n: usize) -> (Dir, String, Vec<Entry>) {
        let dir = root(project).unwrap().1;
        let mut names = String::new();
        let mut entries = Vec::with_capacity(n);
        for i in 0..n {
            let name = format!("f{i:04}.ts");
            let from = names.len() as u32;
            names.push_str(&name);
            entries.push((from..names.len() as u32, false));
            let label = if i.is_multiple_of(WIDTH) {
                "new group"
            } else {
                "other"
            };
            fs::write(project.join(name), format!("αβ\r\nxyxyxy {label}\n")).unwrap();
        }
        (dir, names, entries)
    }

    fn clock() -> Clock {
        Clock::new(Limits::new(30, 1024), Arc::new(AtomicBool::new(false)))
    }

    #[test]
    fn extra_pages_stacks_and_recheck_index_fit_the_existing_reservation() {
        // Names and sorted offsets already belong to the ordinary listing.
        let n = NAMES_BUDGET / 96;
        assert_eq!(size_of::<Stamp>(), 48);
        let lane = STACK
            + WIDTH * size_of::<Leaf>()
            + PAGES_PER_WORKER * (PAGE + 1 + WIDTH * size_of::<Stamp>());
        let recheck = n * (1 + size_of::<Stamp>()) + (n.div_ceil(WIDTH) + 1) * size_of::<Sha256>();
        assert!(WORKERS * lane + recheck < EXTRA_MIB as usize * 1024 * 1024);
    }

    #[test]
    fn every_prefix_is_checked_including_a_partial_tail_and_unchanged_metadata() {
        let temp = tempfile::tempdir().unwrap();
        let n = WIDTH * 5 + 3;
        let (dir, names, entries) = fixture(temp.path(), n);
        let clock = clock();
        let queries = ["absent".to_owned()];
        let mut scan = scanner(&clock, &queries, None).unwrap();
        scan.tree.update(b"root header");
        scan.ordered = Some(Box::new(Ordered {
            names: String::new(),
            entries: vec![],
            omitted: 0,
            lengths: vec![],
            prefixes: vec![scan.tree.clone()],
            stamps: vec![],
        }));
        let plan = Plan {
            dir: &dir,
            clock: &clock,
            names: &names,
            entries: &entries,
            folder: None,
            verify: false,
        };
        assert_eq!(plan.execute(&mut scan).unwrap(), n);
        let mut order = scan.ordered.take().unwrap();
        order.finish(names, entries);
        assert_eq!(order.check(&dir, &clock).unwrap(), scan.bytes);
        assert_eq!(scan.patterns[0].matches, 0);
        for i in [0, 1, order.prefixes.len() - 1] {
            let original = order.prefixes[i].clone();
            order.prefixes[i].update([1]);
            assert_eq!(order.check(&dir, &clock).unwrap_err().status, Status::Stale);
            order.prefixes[i] = original;
        }
        let last = order.stamps.pop().unwrap();
        assert_eq!(order.check(&dir, &clock).unwrap_err().status, Status::Stale);
        order.stamps.push(last);
        let cancel = Clock::new(Limits::new(30, 1024), Arc::new(AtomicBool::new(true)));
        assert_eq!(
            order.check(&dir, &cancel).unwrap_err().status,
            Status::Cancelled
        );

        let name = format!("f{:04}.ts", n - 1);
        let path = temp.path().join(&name);
        let size = fs::metadata(&path).unwrap().len() as usize;
        fs::write(&path, vec![b' '; size]).unwrap();
        // Even giving the changed non-match a matching stamp must not
        // let the content check pass.
        order.stamps[n - 1] = Leaf::inspect(&dir, &name, PAGE).unwrap().observed;
        assert_eq!(order.check(&dir, &clock).unwrap_err().status, Status::Stale);
    }

    #[test]
    fn new_listing_requires_exact_name_boundaries_kinds_and_omissions() {
        let temp = tempfile::tempdir().unwrap();
        let (dir, _, _) = fixture(temp.path(), 3);
        let clock = clock();
        let mut scan = scanner(&clock, &[], None).unwrap();
        let mut order = Ordered {
            names: String::new(),
            entries: vec![],
            lengths: vec![],
            omitted: 0,
            prefixes: vec![],
            stamps: vec![],
        };
        scan.listing
            .read(&dir, |name, _| {
                let start = order.names.len();
                order.names.push_str(name);
                order
                    .entries
                    .push((start as u32..order.names.len() as u32, false));
                order.lengths.push(name.len() as u8);
                Ok(())
            })
            .unwrap();
        let mut matches = |order: &Ordered| {
            order
                .matches(&dir, &mut scan.listing, &clock, &scan.globs)
                .unwrap()
        };
        assert!(matches(&order));
        order.lengths[0] -= 1;
        order.lengths[1] += 1;
        assert!(!matches(&order));
        order.lengths[0] += 1;
        order.lengths[1] -= 1;
        fs::create_dir(temp.path().join(".git")).unwrap();
        assert!(!matches(&order));
        order.omitted = 1;
        assert!(matches(&order));
        fs::write(temp.path().join("added.ts"), "new").unwrap();
        assert!(!matches(&order));
        fs::remove_file(temp.path().join("added.ts")).unwrap();
        fs::remove_file(temp.path().join("f0000.ts")).unwrap();
        fs::create_dir(temp.path().join("f0000.ts")).unwrap();
        assert!(!matches(&order));
    }

    #[test]
    fn headroom_and_selection_limits_precede_dispatch() {
        let mut clock = clock();
        let need = CONTROLLER_MIB + EXTRA_MIB;
        let cpus = WORKERS;
        assert!(capacity(&clock, Some(need), cpus));
        assert!(!capacity(&clock, None, cpus));
        assert!(!capacity(&clock, Some(need - 1), cpus));
        assert!(!capacity(&clock, Some(need), WORKERS - 1));
        clock.limits.pool_mib = Some(256);
        assert!(!capacity(&clock, Some(need), cpus));
        clock.limits.pool_mib = None;
        clock.limits.memory_mib = need - 1;
        assert!(!capacity(&clock, Some(need), cpus));
        clock.limits.memory_mib = need;
        let queries = ["x".to_owned()];
        let root = tempfile::tempdir().unwrap();
        let (dir, names, _) = fixture(root.path(), 1);
        let mut entries = vec![(0..names.len() as u32, false); MIN_ENTRIES];
        let mut scan = scanner(&clock, &queries, None).unwrap();
        assert_eq!(scan.batches(&dir, &names, &entries).unwrap(), 0);
        scan.parallel = Some([0; 2]);
        assert_eq!(scan.batches(&dir, &names, &entries[1..]).unwrap(), 0);
        entries[0].1 = true;
        assert_eq!(scan.batches(&dir, &names, &entries).unwrap(), 0);
        entries[0].1 = false;
        scan.bytes = MAX_TOTAL - 1;
        assert_eq!(scan.batches(&dir, &names, &entries).unwrap(), 0);
        assert_eq!(scan.files, 0);
    }

    #[test]
    fn preflight_is_bounded_and_cannot_authorize_changed_or_cancelled_reads() {
        let project = tempfile::tempdir().unwrap();
        let (dir, names, entries) = fixture(project.path(), 1);
        let path = project.path().join(&names);
        let cancel = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(30, 1024), Arc::clone(&cancel));
        let mut leaves = vec![];
        let n = PAGE - HEADER - names.len();
        fs::write(&path, vec![b' '; n + 1]).unwrap();
        assert!(!reserve(&dir, &clock, &names, &entries, false, None, &mut leaves).unwrap());
        fs::write(&path, vec![b' '; n]).unwrap();
        assert!(reserve(&dir, &clock, &names, &entries, false, None, &mut leaves).unwrap());
        let mut frame = Frame::new(&[]);
        frame.read(&dir, &clock, &leaves, false).unwrap();
        assert_eq!(frame.data.len(), PAGE);
        fs::write(&path, "changed").unwrap();
        assert_eq!(
            frame.read(&dir, &clock, &leaves, false).unwrap_err().status,
            Status::Stale
        );
        assert!(reserve(&dir, &clock, &names, &entries, false, None, &mut leaves).unwrap());
        cancel.store(true, Ordering::SeqCst);
        assert_eq!(
            frame.read(&dir, &clock, &leaves, false).unwrap_err().status,
            Status::Cancelled
        );
        assert_eq!(
            reserve(&dir, &clock, &names, &entries, false, None, &mut leaves)
                .unwrap_err()
                .status,
            Status::Cancelled
        );
    }

    #[test]
    fn both_walks_commit_in_order_across_page_reuse_and_short_last_group() {
        let project = tempfile::tempdir().unwrap();
        let count = 9 * WIDTH + 7;
        let (dir, names, entries) = fixture(project.path(), count);
        let clock = clock();
        let queries = ["xy", "yx", "new group", "αβ", "absent"].map(str::to_owned);
        for verify in [false, true] {
            let mut ordinary = scanner(&clock, &queries, None).unwrap();
            ordinary.verify = verify;
            for (span, _) in &entries {
                let name = &names[span.start as usize..span.end as usize];
                ordinary.file(&dir, name, name, false).unwrap();
            }
            let mut parallel = scanner(&clock, &queries, None).unwrap();
            parallel.verify = verify;
            let plan = Plan {
                dir: &dir,
                clock: &clock,
                names: &names,
                entries: &entries,
                folder: None,
                verify,
            };
            assert_eq!(plan.execute(&mut parallel).unwrap(), count);
            assert_eq!(parallel.bytes, ordinary.bytes);
            assert_eq!(parallel.tree.finalize(), ordinary.tree.finalize());
            for (a, b) in parallel.patterns.iter().zip(&ordinary.patterns) {
                assert_eq!(a.matches, b.matches);
                assert_eq!(a.hits, b.hits);
            }
        }
    }

    #[test]
    fn sandbox_groups_match_serial_source_bytes_on_both_visits() {
        let temp = tempfile::Builder::new()
            .prefix("nymcode-readers-")
            .tempdir_in("/tmp")
            .unwrap();
        let peer = temp.path().join("peer");
        let state = temp.path().join("history");
        fs::create_dir(&peer).unwrap();
        fs::create_dir(&state).unwrap();
        let count = WIDTH * 4 + 3;
        let (_, names, entries) = fixture(&peer, count);
        let clock = clock();
        let queries = ["xy", "new group", "αβ", "absent"].map(str::to_owned);
        let scope =
            folder::Search::bind(&peer, &state, folder::View::Local { parallel: true }).unwrap();
        let dir = scope.folder.dir();
        for verify in [false, true] {
            let terms = if verify { &[][..] } else { &queries[..] };
            let mut serial = scanner(&clock, terms, None).unwrap();
            serial.input = Input::Folder(&scope);
            serial.verify = verify;
            for (span, _) in &entries {
                let name = &names[span.start as usize..span.end as usize];
                serial.file(dir, name, name, false).unwrap();
            }
            let mut grouped = scanner(&clock, terms, None).unwrap();
            grouped.input = Input::Folder(&scope);
            grouped.verify = verify;
            let plan = Plan {
                dir,
                clock: &clock,
                names: &names,
                entries: &entries,
                folder: Some(&scope.folder),
                verify,
            };
            assert_eq!(plan.execute(&mut grouped).unwrap(), count);
            assert_eq!(grouped.bytes, serial.bytes);
            assert_eq!(grouped.tree.finalize(), serial.tree.finalize());
            for (a, b) in grouped.patterns.iter().zip(&serial.patterns) {
                assert_eq!(a.matches, b.matches);
                assert_eq!(a.hits, b.hits);
            }
        }
        let private = state.metadata().unwrap();
        assert!(
            scope
                .folder
                .file_key((private.dev(), private.ino()))
                .is_err()
        );
    }

    #[test]
    fn first_unfit_group_stops_later_reads_and_earlier_failure_wins() {
        let project = tempfile::tempdir().unwrap();
        let (dir, names, entries) = fixture(project.path(), 4 * WIDTH);
        let clock = clock();
        let queries = ["needle".to_owned()];
        let plan = Plan {
            dir: &dir,
            clock: &clock,
            names: &names,
            entries: &entries,
            folder: None,
            verify: false,
        };
        let file = |i: usize| project.path().join(format!("f{i:04}.ts"));
        fs::write(file(WIDTH), vec![b' '; PAGE]).unwrap();
        fs::write(file(2 * WIDTH), [0xff]).unwrap();
        let mut scan = scanner(&clock, &queries, None).unwrap();
        assert_eq!(plan.execute(&mut scan).unwrap(), WIDTH);
        assert_eq!(scan.files, WIDTH);
        fs::write(file(WIDTH - 1), [0xff]).unwrap();
        let mut scan = scanner(&clock, &queries, None).unwrap();
        assert_eq!(plan.execute(&mut scan).unwrap_err().status, Status::Blocked);
        assert_eq!(scan.files, 0);
    }
}
