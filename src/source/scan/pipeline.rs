//! Hash one completed page while the caller screens and searches the next.
//! The worker receives only the file bytes already read by the foreground
//! scan. It cannot open another file or release a result.
use super::{Clock, Digest, PAGE, Problem, Result, Sha256};
use crate::runtime::{CONTROLLER_MIB, headroom_mib};
use std::{
    ops::Range,
    sync::mpsc::{Receiver, SyncSender, sync_channel},
    thread,
};

const MIN_BYTES: usize = 4 * 1024 * 1024;

pub(super) fn fits(clock: &Clock, length: usize) -> bool {
    length >= MIN_BYTES
        && clock.limits.memory_mib > CONTROLLER_MIB
        && thread::available_parallelism().is_ok_and(|n| n.get() >= 2)
        && headroom_mib().is_some_and(|mib| mib > CONTROLLER_MIB)
        && clock.guard().is_ok()
}

struct Part {
    page: Box<[u8]>,
    fresh: Range<usize>,
}

pub(super) struct Pipeline {
    ready: SyncSender<Part>,
    returned: Receiver<Box<[u8]>>,
    spare: Option<Box<[u8]>>,
}

fn lost() -> Problem {
    Problem::blocked("Source identity calculation stopped. No results are available.")
}

impl Pipeline {
    pub(super) fn advance(
        &mut self,
        page: &mut Box<[u8]>,
        fresh: Range<usize>,
        take: usize,
    ) -> Result<()> {
        // Acquire the other page before giving this one up. There are only
        // two allocations, including the scanner's regular 64 KiB buffer.
        let mut next = match self.spare.take() {
            Some(buffer) => buffer,
            None => self.returned.recv().map_err(|_| lost())?,
        };
        next[..fresh.end - take].copy_from_slice(&page[take..fresh.end]);
        self.ready
            .send(Part {
                page: std::mem::replace(page, next),
                fresh,
            })
            .map_err(|_| lost())
    }
}

/// None means no page was consumed and the ordinary scan can start. Once
/// the first read has begun, any error withholds the entire observation.
pub(super) fn run(
    mut hash: Sha256,
    scan: impl FnOnce(&mut Pipeline) -> Result<()>,
) -> Result<Option<Sha256>> {
    let mut spare = Vec::new();
    if spare.try_reserve_exact(PAGE).is_err() {
        return Ok(None);
    }
    spare.resize(PAGE, 0);
    thread::scope(|scope| {
        let (ready, incoming) = sync_channel::<Part>(1);
        let (recycle, returned) = sync_channel(1);
        let Ok(worker) = thread::Builder::new()
            .name("bolt-source".into())
            .stack_size(128 * 1024)
            .spawn_scoped(scope, move || {
                for part in incoming {
                    // Each page may start with bytes already hashed at the
                    // end of its predecessor, including a split character.
                    hash.update(&part.page[part.fresh]);
                    // The caller may have finished its last page or stopped.
                    // Finish all submitted bytes before returning the digest.
                    let _ = recycle.send(part.page);
                }
                hash
            })
        else {
            return Ok(None);
        };
        let result = scan(&mut Pipeline {
            ready,
            returned,
            spare: Some(spare.into_boxed_slice()),
        });
        // The submission end is dropped here, before the join, on every
        // exit from the scanner. No partial digest is installed.
        let hash = worker.join().map_err(|_| lost())?;
        result?;
        Ok(Some(hash))
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;

    #[test]
    fn small_reads_and_exact_memory_floor_stay_serial() {
        let tight = Clock::new(Limits::new(10, CONTROLLER_MIB), Default::default());
        let normal = Clock::new(Limits::new(10, 1024), Default::default());
        assert!(!fits(&tight, MIN_BYTES));
        assert!(!fits(&normal, MIN_BYTES - 1));
    }

    #[test]
    fn the_ordered_stream_hashes_only_fresh_bytes_and_joins_on_failure() {
        let mut base = Sha256::new();
        base.update(b"preceding metadata");
        for fail_at in [0, 1, 32, 64, 65] {
            let mut page = vec![0u8; PAGE].into_boxed_slice();
            let mut expected = base.clone();
            let mut identities = std::collections::BTreeSet::new();
            let result = run(base.clone(), |pipe| {
                let mut carry = 0;
                for n in 0..65usize {
                    if n == fail_at {
                        return Err(Problem::blocked("invalid page"));
                    }
                    identities.insert(page.as_ptr());
                    if n != 0 {
                        assert!(page[..carry].iter().all(|b| *b == (n - 1) as u8));
                    }
                    let end = if n == 64 { carry + 1 } else { PAGE };
                    page[carry..end].fill(n as u8);
                    expected.update(&page[carry..end]);
                    let retain = if n == 64 { 0 } else { 256 + n % 4 };
                    pipe.advance(&mut page, carry..end, end - retain)?;
                    carry = retain;
                }
                Ok(())
            });
            if fail_at == 65 {
                assert_eq!(identities.len(), 2);
                assert_eq!(result.unwrap().unwrap().finalize(), expected.finalize());
            } else {
                assert!(matches!(result,Err(p) if p.reason == "invalid page"));
            }
        }
    }

    #[test]
    fn complete_scan_agrees_on_unicode_seams_line_positions_and_tail_rejection() {
        use super::super::{LOOKAHEAD, scanner};
        use cap_std::{ambient_authority, fs::Dir};
        let folder = tempfile::tempdir().unwrap();
        let dir = Dir::open_ambient_dir(folder.path(), ambient_authority()).unwrap();
        let clock = Clock::new(Limits::new(30, 1024), Default::default());
        let queries = ["needle".into(), "冬🍁".into(), "absent".into()];
        let path = "example.py";
        let scan = |piped: bool| {
            let mut file = dir.open(path).unwrap();
            let n = file.metadata().unwrap().len() as usize;
            let mut state = scanner(&clock, &queries, None).unwrap();
            state.buffer = vec![0; PAGE].into_boxed_slice();
            state.tree.update(b"header");
            if piped {
                state.tree = run(state.tree.clone(), |pipe| {
                    state.scan_pages(&mut file, path, n, Some(pipe))
                })?
                .unwrap();
            } else {
                state.scan_pages(&mut file, path, n, None)?;
            }
            let digest = state.tree.finalize();
            let hits = state
                .patterns
                .into_iter()
                .map(|p| (p.matches, p.hits))
                .collect::<Vec<_>>();
            Ok::<_, Problem>((digest, hits))
        };
        let mut body = Vec::new();
        for n in 1..=8 {
            let edge = n * (PAGE - LOOKAHEAD);
            body.resize(edge - 3, b'\n');
            body.extend_from_slice(b"needle\n");
            body.resize(edge + LOOKAHEAD - n % 4, b' ');
            body.extend_from_slice("冬🍁\n".as_bytes());
        }
        dir.write(path, &body).unwrap();
        let actual = scan(true).unwrap();
        assert_eq!(actual, scan(false).unwrap());
        assert_eq!(actual.1[0].0, 8);
        assert_eq!(actual.1[1].0, 8);
        assert_eq!(actual.1[2].0, 0);
        for tail in [&b"\xff"[..], b"\x1b", b"-----BEGIN PRIVATE KEY-----"] {
            dir.write(path, [body.as_slice(), tail].concat()).unwrap();
            let problem = scan(false).unwrap_err();
            assert_eq!(scan(true).unwrap_err(), problem);
        }
    }
}
