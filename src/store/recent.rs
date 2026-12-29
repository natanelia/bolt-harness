//! Rank finite history pages. Only no-follow metadata is considered here.
//! Store must still check each selected journal or checkpoint before use.
#[cfg(target_os = "linux")]
mod linux;
use super::*;
use cap_std::{
    fs::{DirEntry, ReadDir},
    time::SystemTime,
};
use std::{collections::BTreeSet, io, sync::Mutex, thread};

type Page = BTreeSet<(SystemTime, String)>;
const SERIAL: usize = 512;
const BATCH: usize = 64;
const ID: usize = 32;

#[derive(Clone, Copy)]
struct Layout {
    prefix: &'static [u8],
    suffix: &'static [u8],
}

const TASKS: Layout = Layout {
    prefix: b"",
    suffix: b".nymcode",
};
const SESSIONS: Layout = Layout {
    prefix: b"session-",
    suffix: b".bin",
};

impl Layout {
    fn id(self, name: &[u8]) -> Option<&[u8; ID]> {
        let id: &[u8; ID] = name
            .strip_prefix(self.prefix)?
            .strip_suffix(self.suffix)?
            .try_into()
            .ok()?;
        id.iter()
            .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
            .then_some(id)
    }
}

fn failed(e: io::Error) -> Problem {
    Problem::io("Cannot read private history", e)
}

fn offer(page: &mut Page, limit: usize, modified: SystemTime, id: String) {
    if page.len() == limit
        && page
            .first()
            .is_some_and(|(t, key)| (*t, key) >= (modified, &id))
    {
        return;
    }
    if page.insert((modified, id)) && page.len() > limit {
        page.pop_first();
    }
}

fn rank(page: &mut Page, limit: usize, entry: DirEntry, layout: Layout) -> Result<()> {
    let name = entry.file_name();
    let Some(id) = layout.id(name.as_encoded_bytes()) else {
        return Ok(());
    };
    let meta = entry.metadata().map_err(failed)?;
    if meta.is_file() && !meta.is_symlink() {
        let id = String::from_utf8(id.to_vec()).expect("validated lower-case hex");
        offer(page, limit, meta.modified().map_err(failed)?, id);
    }
    Ok(())
}

fn collect(
    entries: &Mutex<ReadDir>,
    limit: usize,
    clock: &Clock,
    mut page: Page,
    layout: Layout,
) -> Result<Page> {
    // The enumeration cursor is the only shared mutable state. Release
    // the lock before issuing metadata calls or examining any file.
    let mut batch = Vec::with_capacity(BATCH);
    loop {
        clock.guard()?;
        {
            let mut source = entries
                .lock()
                .map_err(|_| Problem::recovery("History listing interrupted."))?;
            for item in source.by_ref().take(BATCH) {
                batch.push(item.map_err(failed)?);
            }
        }
        if batch.is_empty() {
            return Ok(page);
        }
        for entry in batch.drain(..) {
            rank(&mut page, limit, entry, layout)?;
        }
    }
}

pub(super) fn newest(dir: &Dir, limit: usize, clock: &Clock) -> Result<Vec<String>> {
    select(dir, limit, clock, TASKS)
}

pub(super) fn newest_sessions(dir: &Dir, limit: usize, clock: &Clock) -> Result<Vec<String>> {
    select(dir, limit, clock, SESSIONS)
}

fn select(dir: &Dir, limit: usize, clock: &Clock, layout: Layout) -> Result<Vec<String>> {
    if !(1..=50).contains(&limit) {
        return Err(Problem::blocked("Select between 1 and 50 history rows."));
    }
    #[cfg(target_os = "linux")]
    let fast = linux::newest(dir, limit, clock, layout)?;
    #[cfg(not(target_os = "linux"))]
    let fast = None;
    let ids = match fast {
        Some(ids) => ids,
        None => portable(dir, limit, clock, layout)?,
    };
    clock.guard()?;
    // A concurrently changing directory can yield the same name twice.
    // Check only the bounded page, without retaining every encountered ID.
    if ids.iter().enumerate().any(|(i, id)| ids[..i].contains(id)) {
        return Err(Problem::stale(
            "History changed during listing. Retry the page.",
        ));
    }
    Ok(ids)
}

fn portable(dir: &Dir, limit: usize, clock: &Clock, layout: Layout) -> Result<Vec<String>> {
    let mut entries = dir.entries().map_err(failed)?;
    let mut page = Page::new();
    let ordered = |p: Page| p.into_iter().rev().map(|(_, name)| name).collect();
    for i in 0..SERIAL {
        if i % BATCH == 0 {
            clock.guard()?;
        }
        let Some(entry) = entries.next() else {
            return Ok(ordered(page));
        };
        rank(&mut page, limit, entry.map_err(failed)?, layout)?;
    }
    // Only large directories may start short-lived helpers. Each holds
    // at most one batch plus its own top N. A failed spawn costs no rows.
    let helpers = thread::available_parallelism().map_or(0, |n| n.get().saturating_sub(1).min(2));
    let entries = Mutex::new(entries);
    thread::scope(|scope| {
        let mut joins = Vec::with_capacity(helpers);
        for _ in 0..helpers {
            if let Ok(worker) = thread::Builder::new()
                .stack_size(256 * 1024)
                .spawn_scoped(scope, || {
                    collect(&entries, limit, clock, Page::new(), layout)
                })
            {
                joins.push(worker);
            }
        }
        let mut combined = collect(&entries, limit, clock, page, layout)?;
        for join in joins {
            let partial = join
                .join()
                .map_err(|_| Problem::recovery("History listing interrupted."))??;
            for (timestamp, id) in partial {
                offer(&mut combined, limit, timestamp, id);
            }
        }
        Ok(ordered(combined))
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    #[cfg(target_os = "linux")]
    use std::os::unix::ffi::OsStrExt;
    #[cfg(unix)]
    use std::os::unix::fs::symlink;
    use std::{
        fs,
        sync::{
            Arc,
            atomic::{AtomicBool, Ordering},
        },
        time::{Duration, UNIX_EPOCH},
    };

    #[cfg(target_os = "linux")]
    #[test]
    fn linux_and_portable_history_use_the_same_order_and_ignore_non_journals() {
        let root = tempfile::tempdir().unwrap();
        let d = root.path();
        let dir = Dir::open_ambient_dir(d, cap_std::ambient_authority()).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(60, 1024), stop.clone());
        let target = d.join("unrelated");
        fs::write(&target, "outside the inventory").unwrap();
        symlink(&target, d.join(format!("{:032x}.nymcode", 99999))).unwrap();
        fs::create_dir(d.join(format!("{:032x}.nymcode", 99998))).unwrap();
        for name in [
            "A".repeat(32) + ".nymcode",
            "z".repeat(32) + ".nymcode",
            "0".repeat(31) + ".nymcode",
            "a".repeat(32) + ".pin",
            "a".repeat(32) + ".nymcode.old",
        ] {
            fs::write(d.join(name), "skip").unwrap();
        }
        fs::write(
            d.join(std::ffi::OsStr::from_bytes(
                &[&[255u8; 32][..], b".nymcode"].concat(),
            )),
            "skip",
        )
        .unwrap();
        let mut expected = Vec::new();
        let check = |expected: &[(std::time::SystemTime, String)]| {
            let mut sorted = expected.to_vec();
            sorted.sort_unstable_by(|a, b| b.cmp(a));
            for limit in [1, 10, 50] {
                let wanted = sorted
                    .iter()
                    .take(limit)
                    .map(|(_, id)| id.clone())
                    .collect::<Vec<_>>();
                assert_eq!(portable(&dir, limit, &clock, TASKS).unwrap(), wanted);
                let linux = linux::newest(&dir, limit, &clock, TASKS).unwrap();
                if let Some(actual) = linux {
                    assert_eq!(actual, wanted);
                }
                assert_eq!(newest(&dir, limit, &clock).unwrap(), wanted);
            }
        };
        check(&expected);
        for i in 0..1200 {
            let id = format!("{:032x}", i * 7919);
            let f = fs::File::create(d.join(format!("{id}.nymcode"))).unwrap();
            let stamp = UNIX_EPOCH
                + Duration::from_secs(1_700_000_000)
                + Duration::from_nanos((i * 19) % 7);
            f.set_modified(stamp).unwrap();
            expected.push((f.metadata().unwrap().modified().unwrap(), id));
            if matches!(i, 0 | 11 | 57 | 511 | 512 | 690 | 1199) {
                check(&expected);
            }
        }
        // Change an old name's mtime in place and delete the current leader.
        // The directory mtime alone cannot justify a cached ranking.
        let p = d.join(format!("{}.nymcode", expected[0].1));
        let file = fs::OpenOptions::new().write(true).open(&p).unwrap();
        file.set_modified(UNIX_EPOCH + Duration::from_secs(1_800_000_000))
            .unwrap();
        expected[0].0 = file.metadata().unwrap().modified().unwrap();
        check(&expected);
        fs::remove_file(p).unwrap();
        expected.remove(0);
        check(&expected);
        stop.store(true, Ordering::SeqCst);
        assert_eq!(
            newest(&dir, 10, &clock).unwrap_err().status,
            crate::problem::Status::Cancelled
        );
    }

    #[test]
    fn session_page_is_distinct_bounded_and_ordered_by_timestamp_then_id() {
        let root = tempfile::tempdir().unwrap();
        let d = root.path();
        let dir = Dir::open_ambient_dir(d, cap_std::ambient_authority()).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(60, 1024), stop.clone());
        let task = "f".repeat(ID);
        let checkpoint = |id: &str| d.join(format!("session-{id}.bin"));
        let journal = d.join(format!("{task}.nymcode"));
        fs::write(&journal, "task").unwrap();
        fs::create_dir(checkpoint(&"e".repeat(ID))).unwrap();
        for file in [
            format!("session-{task}.nymcode"),
            format!("{task}.bin"),
            format!("session-{task}.bin.tmp"),
            format!("session-0{task}.bin"),
            format!("session-{}.bin", &task[1..]),
            format!("session-{}.bin", "B".repeat(ID)),
            format!("session-{}.bin", "z".repeat(ID)),
        ] {
            fs::write(d.join(file), "skip").unwrap();
        }
        #[cfg(unix)]
        symlink(&journal, checkpoint(&"d".repeat(ID))).unwrap();
        let name = [b"session-".as_slice(), &[255; ID], b".bin"].concat();
        assert!(SESSIONS.id(&name).is_none());
        #[cfg(target_os = "linux")]
        fs::write(d.join(std::ffi::OsStr::from_bytes(&name)), "skip").unwrap();
        assert!(newest_sessions(&dir, 50, &clock).unwrap().is_empty());
        for limit in [0, 51] {
            assert!(newest_sessions(&dir, limit, &clock).is_err());
        }
        let mut expected = Vec::new();
        for i in 0..(SERIAL + BATCH + 1) {
            let id = format!("{i:032x}");
            let file = fs::File::create(checkpoint(&id)).unwrap();
            file.set_modified(UNIX_EPOCH + Duration::from_secs(1_700_000_000 + (i % 3) as u64))
                .unwrap();
            expected.push((file.metadata().unwrap().modified().unwrap(), id));
        }
        expected.sort_unstable_by(|a, b| b.cmp(a));
        for limit in [1, 10, 50] {
            let wanted: Vec<_> = expected
                .iter()
                .take(limit)
                .map(|(_, id)| id.clone())
                .collect();
            assert_eq!(portable(&dir, limit, &clock, SESSIONS).unwrap(), wanted);
            #[cfg(target_os = "linux")]
            if let Some(ids) = linux::newest(&dir, limit, &clock, SESSIONS).unwrap() {
                assert_eq!(ids, wanted);
            }
            assert_eq!(newest_sessions(&dir, limit, &clock).unwrap(), wanted);
        }
        assert_eq!(newest(&dir, 50, &clock).unwrap(), vec![task]);
        fs::remove_file(checkpoint(&expected[0].1)).unwrap();
        assert_eq!(newest_sessions(&dir, 1, &clock).unwrap()[0], expected[1].1);
        stop.store(true, Ordering::SeqCst);
        assert_eq!(
            newest_sessions(&dir, 10, &clock).unwrap_err().status,
            crate::problem::Status::Cancelled
        );
    }
}
