//! Cooperative admission across live controllers using one private state
//! directory. Locks are capabilities for scheduling only. They cannot prove
//! descendant teardown, guest isolation, or actual resource usage.
use super::*;
use crate::{
    runtime::{
        Admission, CLI_MIB, CONTROLLER_MIB, Deadline, MARGIN_MIB, RESERVED_MIB, headroom_mib,
    },
    source::{checked_leaf, regular_leaf},
};
use cap_fs_ext::MetadataExt;
use std::fs::{File as Lock, TryLockError};
use std::time::Duration;

const FOLDER: &str = "memory-pool-v1";
const GATE: &str = "gate";
const MAX_LIVE: u64 = 64;
const MAX_MIB: u64 = 1_048_576;

fn unavailable() -> Problem {
    Problem::blocked("Private memory pool unavailable or inconsistent. No task was started.")
}

fn peak(guest: bool, cli: bool, local_mib: u64) -> u64 {
    // Controller and guest launches share the guest envelope. The CLI
    // and guest never overlap. A resident model can overlap either one.
    let foreground = if guest {
        RESERVED_MIB
    } else if cli {
        CLI_MIB
    } else {
        CONTROLLER_MIB
    };
    foreground.saturating_add(local_mib)
}

fn required(r: &Receipt) -> u64 {
    peak(
        r.frozen.as_ref().is_some_and(|f| f.plan.vm()),
        r.provider == "codex",
        r.local.as_ref().map_or(0, |local| local.memory_mib),
    )
}

fn fits(a: &Admission, task_limit: u64, requested: u64) -> bool {
    let minimum = a.reserved_mib.saturating_add(MARGIN_MIB);
    a.safety_margin_mib == MARGIN_MIB
        && (1..=MAX_MIB).contains(&requested)
        && a.effective_limit_mib <= requested
        && a.participants_before < MAX_LIVE
        && a.reserved_mib >= CONTROLLER_MIB
        && (a.participants_before == 0) == (a.committed_before_mib == 0)
        && a.committed_before_mib >= CONTROLLER_MIB * a.participants_before
        && (a.participants_before != 0 || a.effective_limit_mib == requested)
        && task_limit >= minimum
        && a.available_mib >= minimum
        && a.committed_before_mib.saturating_add(minimum) <= a.effective_limit_mib
}

pub(super) fn valid(r: &Receipt) -> bool {
    match (r.limits.pool_mib, &r.trace.memory.pool) {
        (None, None) => true,
        (Some(limit), Some(a)) => {
            !r.limits.no_history
                && required(r) == a.reserved_mib
                && fits(a, r.limits.memory_mib, limit)
        }
        _ => false,
    }
}

// Zero-byte leases have fresh random identities, independent of task IDs.
// No previous account, source or durable authority is restored on restart.
fn descriptor(name: &str) -> Result<(u64, u64)> {
    let mut fields = name.split('.');
    let random = fields.next().ok_or_else(unavailable)?;
    let amount = |s: Option<&str>| {
        let field = s.ok_or_else(unavailable)?;
        let n: u64 = field.parse().map_err(|_| unavailable())?;
        (n.to_string() == field && (1..=MAX_MIB).contains(&n))
            .then_some(n)
            .ok_or_else(unavailable)
    };
    let limit = amount(fields.next())?;
    let peak = amount(fields.next())?;
    if !valid_hex(random, 32)
        || fields.next() != Some("lease")
        || fields.next().is_some()
        || peak < CONTROLLER_MIB
        || peak + MARGIN_MIB > limit
    {
        return Err(unavailable());
    }
    Ok((limit, peak))
}

fn open(dir: &Dir) -> Result<Dir> {
    let child = || dir.open_dir_nofollow(FOLDER);
    let folder = match child() {
        Ok(dir) => dir,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            // Simultaneous first callers can both observe an absent directory.
            let mut builder = DirBuilder::new();
            #[cfg(unix)]
            cap_std::fs::DirBuilderExt::mode(&mut builder, 0o700);
            #[cfg(not(unix))]
            let _ = &mut builder;
            if let Err(e) = dir.create_dir_with(FOLDER, &builder)
                && e.kind() != std::io::ErrorKind::AlreadyExists
            {
                return Err(unavailable());
            }
            child().map_err(|_| unavailable())?
        }
        Err(_) => return Err(unavailable()),
    };
    private(&folder)?;
    Ok(folder)
}

fn lock_gate(pool: &Dir, clock: &Clock, mut pause: impl FnMut(Duration)) -> Result<Lock> {
    if let Err(e) = pool.symlink_metadata(GATE)
        && e.kind() == std::io::ErrorKind::NotFound
    {
        // Another caller may win creation. Reopen and validate in either case.
        drop(create_file(pool, GATE, true));
    }
    let (file, original) = checked_leaf(pool, GATE, 0).map_err(|_| unavailable())?;
    let gate = file.into_std();
    // A busy gate says nothing about available capacity. Wait only for the
    // short accounting transaction, never for another task to finish.
    let deadline = Deadline::after(Duration::from_millis(32));
    let mut delay = Duration::from_micros(100);
    for attempt in 0..=16 {
        clock.guard()?;
        if attempt != 0 && deadline.expired() {
            break;
        }
        match gate.try_lock() {
            Ok(()) => {
                // A path replacement while waiting must not split the pool
                // between two lock files. Verify the live binding and lock.
                let (probe, current) = checked_leaf(pool, GATE, 0).map_err(|_| unavailable())?;
                if current.dev() != original.dev()
                    || current.ino() != original.ino()
                    || !matches!(probe.into_std().try_lock(), Err(TryLockError::WouldBlock))
                {
                    return Err(unavailable());
                }
                clock.guard()?;
                return Ok(gate);
            }
            Err(TryLockError::Error(_)) => return Err(unavailable()),
            Err(TryLockError::WouldBlock) if attempt < 16 => {
                pause(delay);
                delay = (delay * 2).min(Duration::from_millis(2));
            }
            Err(TryLockError::WouldBlock) => break,
        }
    }
    Err(Problem::exhausted(
        "Another task is reserving shared memory. No dispatch.",
    ))
}

fn inspect(pool: &Dir, clock: &Clock, a: &mut Admission) -> Result<()> {
    let mut names = Vec::with_capacity(MAX_LIVE as usize);
    for item in pool.entries().map_err(|_| unavailable())? {
        clock.guard()?;
        let name = item.map_err(|_| unavailable())?.file_name();
        if name == GATE {
            continue;
        }
        if names.len() >= MAX_LIVE as usize {
            return Err(unavailable());
        }
        let name = name.into_string().map_err(|_| unavailable())?;
        names.push((descriptor(&name)?, name));
    }
    for ((limit, amount), name) in names {
        clock.guard()?;
        let (file, meta) = checked_leaf(pool, &name, 0).map_err(|_| unavailable())?;
        let handle = file.into_std();
        match handle.try_lock() {
            Err(TryLockError::WouldBlock) => {
                a.committed_before_mib += amount;
                a.effective_limit_mib = a.effective_limit_mib.min(limit);
                a.participants_before += 1;
            }
            Err(TryLockError::Error(_)) => return Err(unavailable()),
            Ok(()) => {
                // The previous controller exited or dropped its lease. Reclaim
                // only this empty slot in the private scheduler namespace.
                let live = pool.symlink_metadata(&name).map_err(|_| unavailable())?;
                if !regular_leaf(&live, 0) || live.dev() != meta.dev() || live.ino() != meta.ino() {
                    return Err(unavailable());
                }
                pool.remove_file(&name).map_err(|_| unavailable())?;
            }
        }
    }
    Ok(())
}

impl Store {
    pub fn reserve_capacity(&self, r: &mut Receipt, clock: &Clock) -> Result<Lock> {
        clock.guard()?;
        let limit = r.limits.pool_mib.ok_or_else(unavailable)?;
        let pool = open(&self.dir)?;
        let _gate = lock_gate(&pool, clock, std::thread::sleep)?;
        let mut a = Admission {
            effective_limit_mib: limit,
            participants_before: 0,
            committed_before_mib: 0,
            reserved_mib: required(r),
            safety_margin_mib: MARGIN_MIB,
            available_mib: 0,
        };
        inspect(&pool, clock, &mut a)?;
        // The host sample already reflects resident peer pages. Check it
        // separately. Never add it to the sum of logical commitments.
        a.available_mib = headroom_mib().ok_or_else(unavailable)?;
        if !fits(&a, r.limits.memory_mib, limit) {
            return Err(Problem::exhausted(format!(
                "Shared admission declined. {} participants reserve {} MiB. This task needs {} MiB plus {} MiB margin. Pool {} MiB, task {} MiB, available {} MiB.",
                a.participants_before,
                a.committed_before_mib,
                a.reserved_mib,
                MARGIN_MIB,
                a.effective_limit_mib,
                r.limits.memory_mib,
                a.available_mib
            )));
        }
        clock.guard()?;
        let name = format!("{}.{limit}.{}.lease", id()?, a.reserved_mib);
        let lease = create_file(&pool, &name, true)?.into_std();
        lease.try_lock().map_err(|_| unavailable())?;
        // Refuse filesystems that cannot demonstrate exclusion across opens.
        let probe = checked_leaf(&pool, &name, 0)?.0.into_std();
        if !matches!(probe.try_lock(), Err(TryLockError::WouldBlock)) {
            return Err(unavailable());
        }
        r.trace.memory.pool = Some(a);
        clock.guard()?;
        Ok(lease)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_busy_gate_can_clear_but_cancellation_and_persistent_contention_stop_admission() {
        use std::sync::{
            Arc,
            atomic::{AtomicBool, Ordering},
        };
        let root = tempfile::tempdir().unwrap();
        let pool = Dir::open_ambient_dir(root.path(), cap_std::ambient_authority()).unwrap();
        let stopped = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(crate::runtime::Limits::new(20, 512), stopped.clone());
        let now = || lock_gate(&pool, &clock, |_| panic!("uncontended gate slept"));
        let mut first = Some(now().unwrap());
        let mut waits = Vec::new();
        let second = lock_gate(&pool, &clock, |delay| {
            waits.push(delay);
            drop(first.take());
        })
        .unwrap();
        assert_eq!(waits, [Duration::from_micros(100)]);
        waits.clear();
        let full = lock_gate(&pool, &clock, |delay| waits.push(delay)).unwrap_err();
        assert_eq!(full.status, Status::Exhausted);
        assert!(!waits.is_empty() && waits.len() <= 16);
        assert!(waits.iter().all(|d| *d <= Duration::from_millis(2)));
        let cancelled =
            lock_gate(&pool, &clock, |_| stopped.store(true, Ordering::SeqCst)).unwrap_err();
        assert_eq!(cancelled.status, Status::Cancelled);
        drop(second);
        assert_eq!(now().unwrap_err().status, Status::Cancelled);
    }

    #[cfg(unix)]
    #[test]
    fn do_not_acquire_an_unlinked_gate_after_waiting() {
        let root = tempfile::tempdir().unwrap();
        let pool = Dir::open_ambient_dir(root.path(), cap_std::ambient_authority()).unwrap();
        let clock = Clock::new(crate::runtime::Limits::new(20, 512), Default::default());
        let mut guard = Some(lock_gate(&pool, &clock, |_| panic!("already held")).unwrap());
        let renamed = lock_gate(&pool, &clock, |_| {
            pool.remove_file(GATE).unwrap();
            drop(create_file(&pool, GATE, true).unwrap());
            drop(guard.take());
        })
        .unwrap_err();
        assert_eq!(renamed.status, Status::Blocked);
        assert!(lock_gate(&pool, &clock, |_| panic!("stale lock")).is_ok());
    }

    #[test]
    fn share_the_margin_and_budget_a_resident_peer_even_during_checks() {
        assert_eq!(peak(true, true, 0), 640);
        assert_eq!(peak(true, false, 512), 1152);
        assert_eq!(peak(false, true, 0), 384);
        assert_eq!(peak(false, false, 512), 544);
        let base = Admission {
            effective_limit_mib: 4096,
            participants_before: 1,
            committed_before_mib: 768,
            reserved_mib: 1536,
            safety_margin_mib: 128,
            available_mib: 1664,
        };
        assert!(fits(&base, 1664, 4096));
        assert!(!fits(&base, 1663, 4096));
        assert!(!fits(
            &Admission {
                available_mib: 1663,
                ..base
            },
            4096,
            4096
        ));
        let full = Admission {
            participants_before: 2,
            committed_before_mib: 768 + 1536,
            ..base
        };
        assert!(fits(&full, 4096, 4096));
        assert!(!fits(
            &Admission {
                committed_before_mib: full.committed_before_mib + 129,
                ..full
            },
            4096,
            4096
        ));
        for field in [0, u64::MAX] {
            assert!(!fits(
                &Admission {
                    reserved_mib: field,
                    ..base
                },
                4096,
                4096
            ));
            assert!(!fits(
                &Admission {
                    participants_before: field,
                    ..base
                },
                4096,
                4096
            ));
            assert!(!fits(
                &Admission {
                    committed_before_mib: field,
                    ..base
                },
                4096,
                4096
            ));
            assert!(!fits(
                &Admission {
                    effective_limit_mib: field,
                    ..base
                },
                4096,
                4096
            ));
        }
    }

    #[test]
    fn parse_only_bounded_canonical_private_lease_names() {
        let label = "f".repeat(32);
        assert_eq!(
            descriptor(&format!("{label}.160.32.lease")).unwrap(),
            (160, 32)
        );
        for s in [
            "500.00032.lease",
            "32.32.lease",
            "159.32.lease",
            "500.32.lease.1",
            "500.32.LEASE",
            "500.1.lease",
            "500.abc.lease",
            "1048577.512.lease",
        ] {
            assert!(descriptor(&format!("{label}.{s}")).is_err());
        }
    }
}
