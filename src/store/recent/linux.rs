//! Read fixed-size task names into bounded batches. This only selects IDs.
//! The existing journal reader still authorizes and replays each visible row.
use super::{BATCH, Clock, Dir, Mutex, Problem, Result, SERIAL, failed, thread};
use rustix::{
    fs::{AtFlags, FileType, Mode, OFlags, RawDir, StatxFlags, openat, statx},
    io::Errno,
};
use std::{cmp::Reverse, collections::BinaryHeap, ffi::CStr, mem::MaybeUninit, os::fd::OwnedFd};

const ID: usize = 32;
type Name = [u8; ID + 6]; // lower-case hex, ".bolt" and NUL
type Item = ((i64, u32), Name);
type Page = BinaryHeap<Reverse<Item>>;
type Entries<'a> = RawDir<'a, &'a OwnedFd>;

fn offer(page: &mut Page, limit: usize, item: Item) {
    if page.len() < limit {
        page.push(Reverse(item));
    } else if let Some(mut min) = page.peek_mut()
        && item > min.0
    {
        *min = Reverse(item);
    }
}

fn take(source: &mut Entries<'_>, names: &mut Vec<Name>) -> Result<bool> {
    names.clear();
    for _ in 0..BATCH {
        let Some(entry) = source.next() else {
            return Ok(false);
        };
        let e = entry.map_err(|e| failed(e.into()))?;
        let name = e.file_name().to_bytes_with_nul();
        if let Ok(name) = <&Name>::try_from(name)
            && name[ID..] == *b".bolt\0"
            && name[..ID]
                .iter()
                .all(|b| matches!(b,b'0'..=b'9'|b'a'..=b'f'))
        {
            names.push(*name);
        }
    }
    Ok(true)
}

fn rank(dir: &Dir, names: &[Name], limit: usize, page: &mut Page) -> Result<bool> {
    let mask = StatxFlags::TYPE | StatxFlags::MTIME;
    for name in names {
        // Only a validated single filename can reach this descriptor-relative
        // query. Never trust dirent.d_type, follow a link, or request stale data.
        let path =
            CStr::from_bytes_with_nul(name).map_err(|_| Problem::recovery("Invalid task name."))?;
        let meta = match statx(
            dir,
            path,
            AtFlags::SYMLINK_NOFOLLOW | AtFlags::NO_AUTOMOUNT,
            mask,
        ) {
            Ok(m)
                if m.stx_mask & mask.bits() == mask.bits()
                    && m.stx_mtime.tv_nsec < 1_000_000_000 =>
            {
                m
            }
            Ok(_) | Err(Errno::NOSYS | Errno::PERM | Errno::INVAL | Errno::OPNOTSUPP) => {
                return Ok(false);
            }
            Err(e) => return Err(failed(e.into())),
        };
        if FileType::from_raw_mode(meta.stx_mode.into()) == FileType::RegularFile {
            offer(
                page,
                limit,
                ((meta.stx_mtime.tv_sec, meta.stx_mtime.tv_nsec), *name),
            );
        }
    }
    Ok(true)
}

fn collect(
    entries: &Mutex<Entries<'_>>,
    dir: &Dir,
    limit: usize,
    clock: &Clock,
    mut page: Page,
) -> Result<Option<Page>> {
    let mut names = Vec::with_capacity(BATCH);
    loop {
        clock.guard()?;
        let more = {
            let mut input = entries
                .lock()
                .map_err(|_| Problem::recovery("History listing interrupted."))?;
            take(&mut input, &mut names)?
        };
        if !rank(dir, &names, limit, &mut page)? {
            return Ok(None);
        }
        if !more {
            return Ok(Some(page));
        }
    }
}

fn ordered(page: Page) -> Vec<String> {
    page.into_sorted_vec()
        .into_iter()
        .map(|Reverse((_, name))| {
            String::from_utf8(name[..ID].to_vec()).expect("validated lower-case hex")
        })
        .collect()
}

pub(super) fn newest(dir: &Dir, limit: usize, clock: &Clock) -> Result<Option<Vec<String>>> {
    // Open an independent cursor under the already validated private root.
    // A fallback must never inherit a half-consumed directory stream.
    let flags = OFlags::DIRECTORY | OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW;
    let fd = openat(dir, c".", flags, Mode::empty()).map_err(|e| failed(e.into()))?;
    let mut storage = [MaybeUninit::uninit(); 32 * 1024];
    let mut input = RawDir::new(&fd, &mut storage);
    let mut page = Page::with_capacity(limit);
    let mut names = Vec::with_capacity(BATCH);
    for _ in 0..SERIAL.div_ceil(BATCH) {
        clock.guard()?;
        let more = take(&mut input, &mut names)?;
        if !rank(dir, &names, limit, &mut page)? {
            return Ok(None);
        }
        if !more {
            return Ok(Some(ordered(page)));
        }
    }
    let helpers = thread::available_parallelism().map_or(0, |n| n.get().saturating_sub(1).min(2));
    let entries = Mutex::new(input);
    thread::scope(|scope| {
        let mut joins = Vec::with_capacity(helpers);
        for _ in 0..helpers {
            if let Ok(worker) = thread::Builder::new()
                .stack_size(256 * 1024)
                .spawn_scoped(scope, || {
                    collect(&entries, dir, limit, clock, Page::with_capacity(limit))
                })
            {
                joins.push(worker);
            }
        }
        let Some(mut page) = collect(&entries, dir, limit, clock, page)? else {
            return Ok(None);
        };
        for handle in joins {
            let Some(part) = handle
                .join()
                .map_err(|_| Problem::recovery("History listing interrupted."))??
            else {
                return Ok(None);
            };
            for Reverse(item) in part {
                offer(&mut page, limit, item);
            }
        }
        Ok(Some(ordered(page)))
    })
}
