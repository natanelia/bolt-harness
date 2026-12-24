//! A suspend-aware deadline never uses the civil clock on launch platforms.
//! Only durations are compared. Samples never cross a host or a process restart.
use std::time::Duration;

#[cfg(any(target_os = "linux", target_os = "macos"))]
pub(super) fn boot_us() -> Option<u64> {
    #[cfg(target_os = "linux")]
    const ID: libc::clockid_t = libc::CLOCK_BOOTTIME;
    // Darwin MONOTONIC_RAW includes time asleep. UPTIME_RAW excludes it.
    #[cfg(target_os = "macos")]
    const ID: libc::clockid_t = libc::CLOCK_MONOTONIC_RAW;
    let mut t = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: success initializes a writable timespec belonging to this call.
    if unsafe { libc::clock_gettime(ID, &mut t) } != 0 || !(0..1_000_000_000).contains(&t.tv_nsec) {
        return None;
    }
    u64::try_from(t.tv_sec)
        .ok()?
        .checked_mul(1_000_000)?
        .checked_add(t.tv_nsec as u64 / 1000)
}

#[cfg(windows)]
pub(super) fn boot_us() -> Option<u64> {
    // SAFETY: this system-wide millisecond clock takes no arguments and
    // includes suspended time. Granularity varies with the system timer.
    unsafe { windows_sys::Win32::System::SystemInformation::GetTickCount64() }.checked_mul(1000)
}

#[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
pub(super) fn boot_us() -> Option<u64> {
    // Unsupported profiles can still use the portable CLI. Moving time
    // behind the starting sample invalidates operations conservatively.
    super::wall_ms().checked_mul(1000)
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct Deadline {
    start: Option<u64>,
    limit_us: u64,
}

impl Deadline {
    pub(crate) fn after(limit: Duration) -> Self {
        Self {
            start: boot_us(),
            limit_us: limit.as_micros().try_into().unwrap_or(u64::MAX),
        }
    }

    fn expired_at(self, now: Option<u64>) -> bool {
        self.start
            .zip(now)
            .and_then(|(start, end)| end.checked_sub(start))
            .is_none_or(|spent| spent >= self.limit_us)
    }

    pub(crate) fn expired(self) -> bool {
        self.expired_at(boot_us())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn relative_deadlines_close_at_equality_and_on_lost_clock() {
        let d = Deadline {
            start: Some(20),
            limit_us: 100,
        };
        assert!(!d.expired_at(Some(119)));
        assert!(d.expired_at(Some(120)));
        assert!(d.expired_at(Some(19)));
        assert!(d.expired_at(None));
        assert!(Deadline { start: None, ..d }.expired_at(Some(1)));
        assert!(Deadline::after(Duration::ZERO).expired());
        assert!(!Deadline::after(Duration::from_secs(60)).expired());
    }
}
