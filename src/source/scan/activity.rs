//! A full live comparison can still mix moments across files. Watch for
//! concurrent edits *during* a walk that might omit a second pass. An event
//! only invalidates the shortcut. No watch can stand in for reading source.
//! Unavailable coverage takes the ordinary two-walk path. Nothing stays open
//! between requests and this does not claim an atomic filesystem snapshot.
use super::{Dir, Metadata};

#[cfg(target_os = "linux")]
use {
    super::MetadataExt,
    rustix::fs::{fstatfs, inotify},
    std::os::fd::{AsRawFd, OwnedFd},
};

#[derive(Default)]
pub(super) struct Activity {
    #[cfg(target_os = "linux")]
    active: Option<Monitor>,
}

#[cfg(target_os = "linux")]
struct Monitor {
    events: OwnedFd,
    device: Option<u64>,
    directories: usize,
}

#[cfg(target_os = "linux")]
impl Monitor {
    fn register(&mut self, dir: &Dir, meta: &Metadata) -> bool {
        use inotify::WatchFlags as W;
        // Only the covered local Linux profiles can use this optimization.
        // Never span another device. Bound kernel resources per operation.
        if self.directories == 256 || *self.device.get_or_insert(meta.dev()) != meta.dev() {
            return false;
        }
        if self.directories == 0 {
            const EXT: u32 = 0xef53;
            const BTRFS: u32 = 0x9123_683e;
            const XFS: u32 = 0x5846_5342;
            const TMPFS: u32 = 0x0102_1994;
            const OVERLAY: u32 = 0x794c_7630;
            if !fstatfs(dir)
                .is_ok_and(|fs| matches!(fs.f_type as u32, EXT | BTRFS | XFS | TMPFS | OVERLAY))
            {
                return false;
            }
        }
        // Follow the controller's already validated handle, never the
        // caller's mutable path. No file names from notifications are used.
        let object = format!("/proc/self/fd/{}", dir.as_raw_fd());
        let mask = W::ONLYDIR
            | W::ATTRIB
            | W::CLOSE_WRITE
            | W::MODIFY
            | W::CREATE
            | W::DELETE
            | W::DELETE_SELF
            | W::MOVE
            | W::MOVE_SELF;
        self.directories += 1;
        inotify::add_watch(&self.events, object, mask).is_ok()
    }

    fn quiet(self) -> bool {
        // Any bytes, overflow, lost watch, interrupted read or other error
        // mean a second read is necessary. Do not parse or log the events.
        self.directories > 0
            && matches!(
                rustix::io::read(&self.events, &mut [0_u8; 512]),
                Err(rustix::io::Errno::WOULDBLOCK)
            )
    }
}

impl Activity {
    pub(super) fn begin() -> Self {
        Self {
            #[cfg(target_os = "linux")]
            active: inotify::init(inotify::CreateFlags::CLOEXEC | inotify::CreateFlags::NONBLOCK)
                .ok()
                .map(|events| Monitor {
                    events,
                    device: None,
                    directories: 0,
                }),
        }
    }

    pub(super) fn directory(&mut self, dir: &Dir, meta: &Metadata) {
        #[cfg(target_os = "linux")]
        if let Some(active) = &mut self.active
            && !active.register(dir, meta)
        {
            self.active = None;
        }
        #[cfg(not(target_os = "linux"))]
        let _ = (dir, meta);
    }

    pub(super) fn quiet(&mut self) -> bool {
        #[cfg(target_os = "linux")]
        {
            self.active.take().is_some_and(Monitor::quiet)
        }
        #[cfg(not(target_os = "linux"))]
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_coverage_never_suppresses_a_walk() {
        assert!(!Activity::default().quiet());
        assert!(!Activity::begin().quiet());
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn covered_walk_does_not_survive_a_write_or_a_second_use() {
        let temp = tempfile::tempdir().unwrap();
        let (_, root) = super::super::root(temp.path()).unwrap();
        let file = temp.path().join("a.py");
        std::fs::write(&file, "first").unwrap();
        let meta = root.dir_metadata().unwrap();
        let observe = || {
            let mut window = Activity::begin();
            window.directory(&root, &meta);
            window
        };
        let mut first = observe();
        assert_eq!(std::fs::read(&file).unwrap(), b"first");
        if first.quiet() {
            assert!(!first.quiet());
        }
        let mut touched = observe();
        std::fs::write(&file, "other").unwrap();
        std::fs::write(&file, "first").unwrap();
        assert!(!touched.quiet());
        let mut overflow = observe();
        for _ in 0..256 {
            overflow.directory(&root, &meta);
        }
        assert!(!overflow.quiet());
        assert!(!observe().active.is_some_and(|mut m| {
            m.device = Some(u64::MAX);
            m.register(&root, &meta)
        }));
    }
}
