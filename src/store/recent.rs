//! Rank finite history pages. Only no-follow metadata is considered here.
//! Every selected journal is subsequently opened and replayed by Store.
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

fn failed(e: io::Error) -> Problem {
    Problem::io("Cannot read task history", e)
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

fn rank(page: &mut Page, limit: usize, entry: DirEntry) -> Result<()> {
    let Ok(mut name) = entry.file_name().into_string() else {
        return Ok(());
    };
    if !name
        .strip_suffix(".bolt")
        .is_some_and(|id| valid_hex(id, 32))
    {
        return Ok(());
    }
    let meta = entry.metadata().map_err(failed)?;
    if meta.is_file() && !meta.is_symlink() {
        name.truncate(32);
        offer(page, limit, meta.modified().map_err(failed)?, name);
    }
    Ok(())
}

fn collect(entries: &Mutex<ReadDir>, limit: usize, clock: &Clock, mut page: Page) -> Result<Page> {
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
            rank(&mut page, limit, entry)?;
        }
    }
}

pub(super) fn newest(dir: &Dir, limit: usize, clock: &Clock) -> Result<Vec<String>> {
    if !(1..=50).contains(&limit) {
        return Err(Problem::blocked("Select between 1 and 50 history rows."));
    }
    #[cfg(target_os = "linux")]
    if let Some(ids) = linux::newest(dir, limit, clock)? {
        return Ok(ids);
    }
    portable(dir, limit, clock)
}

fn portable(dir: &Dir, limit: usize, clock: &Clock) -> Result<Vec<String>> {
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
        rank(&mut page, limit, entry.map_err(failed)?)?;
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
                .spawn_scoped(scope, || collect(&entries, limit, clock, Page::new()))
            {
                joins.push(worker);
            }
        }
        let mut combined = collect(&entries, limit, clock, page)?;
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

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::{
        fs,
        os::unix::{ffi::OsStrExt, fs::symlink},
        sync::{
            Arc,
            atomic::{AtomicBool, Ordering},
        },
        time::{Duration, UNIX_EPOCH},
    };

    #[test]
    fn linux_and_portable_history_use_the_same_order_and_ignore_non_journals() {
        let root = tempfile::tempdir().unwrap();
        let d = root.path();
        let dir = Dir::open_ambient_dir(d, cap_std::ambient_authority()).unwrap();
        let stop = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(60, 1024), stop.clone());
        let target = d.join("unrelated");
        fs::write(&target, "outside the inventory").unwrap();
        symlink(&target, d.join(format!("{:032x}.bolt", 99999))).unwrap();
        fs::create_dir(d.join(format!("{:032x}.bolt", 99998))).unwrap();
        for name in [
            "A".repeat(32) + ".bolt",
            "z".repeat(32) + ".bolt",
            "0".repeat(31) + ".bolt",
            "a".repeat(32) + ".pin",
            "a".repeat(32) + ".bolt.old",
        ] {
            fs::write(d.join(name), "skip").unwrap();
        }
        fs::write(
            d.join(std::ffi::OsStr::from_bytes(
                &[&[255u8; 32][..], b".bolt"].concat(),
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
                assert_eq!(portable(&dir, limit, &clock).unwrap(), wanted);
                let linux = linux::newest(&dir, limit, &clock).unwrap();
                if let Some(actual) = linux {
                    assert_eq!(actual, wanted);
                }
                assert_eq!(newest(&dir, limit, &clock).unwrap(), wanted);
            }
        };
        check(&expected);
        for i in 0..1200 {
            let id = format!("{:032x}", i * 7919);
            let f = fs::File::create(d.join(format!("{id}.bolt"))).unwrap();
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
        let p = d.join(format!("{}.bolt", expected[0].1));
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
}
