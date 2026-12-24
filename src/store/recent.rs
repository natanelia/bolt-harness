//! Rank finite history pages. Only no-follow metadata is considered here.
//! Every selected journal is subsequently opened and replayed by Store.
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
