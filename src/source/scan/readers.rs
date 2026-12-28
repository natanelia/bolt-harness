//! Ordered parallel reads for an explicitly requested live root scan.
//! A sorted preflight admits each group. Workers never share descriptors
//! for individual files. Only the caller updates the revision and results.
use super::*;
use crate::runtime::{CONTROLLER_MIB, headroom_mib};
use crate::source::native::Leaf;
use std::{
    sync::mpsc::{Receiver, SyncSender, sync_channel},
    thread,
};

pub(super) const WORKERS: usize = 3;
const WIDTH: usize = 96;
const MIN_ENTRIES: usize = 4096;
const EXTRA_MIB: u64 = 2;
const PAGES_PER_WORKER: usize = 2;
const STACK: usize = 128 * 1024;
type Entry = (std::ops::Range<u32>, bool);

// Match Scan::mark followed by the file size. The byte allowance includes
// the entire canonical header as well as the file data, path and mode.
const HEADER: usize = 1 + 8 + 8 + 8 + 4 + 8;

// A worker receives a slot only when this entire group fits. All
// metadata, including the name binding before open, stays on that
// worker. The controller receives a single canonical hash input.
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
    bytes: u64,
}
impl<'a> Frame<'a> {
    fn new(patterns: &[Pattern<'a>]) -> Self {
        Self {
            data: Vec::with_capacity(PAGE),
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
            bytes: 0,
        }
    }

    fn read(&mut self, dir: &Dir, clock: &Clock, leaves: &[Leaf<'_>], verify: bool) -> Result<()> {
        self.data.clear();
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
            frame.resize(at + leaf.len(), 0);
            let data = &mut frame[at..];
            clock.guard()?;
            leaf.consume(dir, |file| {
                if !data.is_empty() {
                    clock.guard()?;
                    file.read_exact(data)
                        .map_err(|e| Problem::io("Cannot read source page", e))?;
                }
                Ok(())
            })?;
            self.bytes += data.len() as u64;
            if !verify {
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
        scan.tree.update(&self.data);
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
                    let frame = Frame::new(if self.verify { &[] } else { &scan.patterns });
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
        && cpus > WORKERS
}

impl Scan<'_> {
    pub(super) fn batches(&mut self, dir: &Dir, names: &str, entries: &[Entry]) -> Result<usize> {
        // Charge the worst-case page for every group before dispatch.
        // At most two pages and one metadata vector per worker are live.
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
    fn headroom_and_selection_limits_precede_dispatch() {
        let mut clock = clock();
        let need = CONTROLLER_MIB + EXTRA_MIB;
        let cpus = WORKERS + 1;
        assert!(capacity(&clock, Some(need), cpus));
        assert!(!capacity(&clock, None, cpus));
        assert!(!capacity(&clock, Some(need - 1), cpus));
        assert!(!capacity(&clock, Some(need), WORKERS));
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
            .prefix("bolt-readers-")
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
