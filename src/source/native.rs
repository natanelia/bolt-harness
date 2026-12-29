//! A single validated Linux leaf for capture, parallel search and comparison
//! against an approved snapshot. Names cannot contain separators.
//! A descriptor is never a substitute for rechecking its directory entry.
use super::*;
use rustix::fs::{AtFlags, FileType, Mode, OFlags, ResolveFlags, Stat, fstat, openat2, statat};

pub(super) struct Leaf<'a> {
    pub(super) name: &'a str,
    pub(super) observed: Stamp,
}

// Exact preimage for a selected ordinary file. Keep only the fields
// we compare. An extra link is always a mismatch. Timestamps include
// nanoseconds and never substitute for reading bytes.
#[derive(Clone, Copy, Eq, PartialEq)]
pub(super) struct Stamp {
    pub(super) st_dev: u64,
    pub(super) st_ino: u64,
    pub(super) st_mode: u32,
    len: u32,
    mtime: i64,
    ctime: i64,
    mtime_ns: u32,
    ctime_ns: u32,
}

impl Stamp {
    fn from_stat(m: &Stat) -> Option<Self> {
        if m.st_nlink != 1 {
            return None;
        }
        Some(Self {
            st_dev: m.st_dev,
            st_ino: m.st_ino,
            st_mode: m.st_mode,
            len: m.st_size.try_into().ok()?,
            mtime: m.st_mtime,
            ctime: m.st_ctime,
            mtime_ns: m.st_mtime_nsec.try_into().ok()?,
            ctime_ns: m.st_ctime_nsec.try_into().ok()?,
        })
    }
}

// Only source capture uses this path. Controller state, operator inputs
// and untrusted journals retain their existing portable readers.
pub(super) fn selected_text(
    dir: &Dir,
    name: &str,
    limit: usize,
) -> Result<(String, FileHash, u32)> {
    let leaf = Leaf::checked(dir, name, limit)?;
    let body = leaf.consume(dir, |f| {
        read_bytes(f, leaf.len()).map_err(|e| Problem::io("File read failed", e))
    })?;
    let m = &leaf.observed;
    Ok((
        disclose_text(body)?,
        file_identity(m.st_dev, m.st_ino),
        m.st_mode & 0o7777,
    ))
}

impl<'a> Leaf<'a> {
    pub(super) fn inspect(dir: &Dir, name: &'a str, limit: usize) -> Option<Self> {
        Self::checked(dir, name, limit).ok()
    }

    fn checked(dir: &Dir, name: &'a str, limit: usize) -> Result<Self> {
        if !component_ok(name) {
            return Err(Problem::blocked("Unsupported file name or path alias."));
        }
        let observed = statat(dir, name, AtFlags::SYMLINK_NOFOLLOW)
            .map_err(|e| Problem::io("Cannot inspect the selected file", e.into()))?;
        if FileType::from_raw_mode(observed.st_mode) != FileType::RegularFile {
            return Err(Problem::blocked(
                "Only regular, non-link files can be read.",
            ));
        }
        if observed.st_size as u64 > limit as u64 {
            return Err(Problem::exhausted(
                "The selected file exceeds its byte limit.",
            ));
        }
        if observed.st_nlink != 1 || observed.st_mode & 0o7000 != 0 {
            return Err(Problem::blocked(
                "Special modes, hard links, oversized files and non-regular files are excluded.",
            ));
        }
        let observed = Stamp::from_stat(&observed).ok_or_else(stale_source)?;
        Ok(Self { name, observed })
    }

    pub(super) fn len(&self) -> usize {
        self.observed.len as usize
    }

    fn open(&self, dir: &Dir) -> Result<fs::File> {
        let file = match openat2(
            dir,
            self.name,
            OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NOCTTY | OFlags::NONBLOCK,
            Mode::empty(),
            ResolveFlags::BENEATH | ResolveFlags::NO_MAGICLINKS,
        ) {
            Ok(fd) => fs::File::from(fd),
            Err(rustix::io::Errno::NOSYS) => checked_leaf(dir, self.name, self.len())?.0.into_std(),
            Err(e) => {
                return Err(Problem::io(
                    "Cannot open the selected file safely",
                    e.into(),
                ));
            }
        };
        let actual =
            fstat(&file).map_err(|e| Problem::io("Cannot identify the selected file", e.into()))?;
        if Stamp::from_stat(&actual) != Some(self.observed) {
            return Err(Problem::stale("The file changed during opening."));
        }
        Ok(file)
    }

    fn check_name(&self, dir: &Dir) -> Result<()> {
        let current = statat(dir, self.name, AtFlags::SYMLINK_NOFOLLOW)
            .map_err(|e| Problem::io("Cannot confirm the selected file", e.into()))?;
        if Stamp::from_stat(&current) != Some(self.observed) {
            return Err(Problem::stale("The selected file changed while reading."));
        }
        Ok(())
    }

    // Ask for one byte beyond the admitted length, including for empty
    // files. Never hash that sentinel or publish an incomplete page.
    // Keep the checked descriptor open through the final name lookup.
    // Its inode cannot be recycled, so the closing stat also checks the
    // open object's size, mode, link count and timestamps.
    pub(super) fn read_page(
        &self,
        dir: &Dir,
        clock: &crate::runtime::Clock,
        dst: &mut [u8],
    ) -> Result<()> {
        debug_assert_eq!(dst.len(), self.len() + 1);
        let mut file = self.open(dir)?;
        clock.guard()?;
        let n = file
            .read(dst)
            .map_err(|e| Problem::io("Cannot read source page", e))?;
        if n != self.len() {
            return Err(Problem::stale("The selected file changed while reading."));
        }
        self.check_name(dir)
    }

    // Match the portable reader's regular file, link, mode, timestamp,
    // identity, length and EOF checks. Never read a changed preimage.
    pub(super) fn consume<T>(
        &self,
        dir: &Dir,
        read: impl FnOnce(&mut fs::File) -> Result<T>,
    ) -> Result<T> {
        let mut file = self.open(dir)?;
        let value = read(&mut file)?;
        if file
            .read(&mut [0])
            .map_err(|e| Problem::io("Cannot confirm end of file", e))?
            != 0
            || Stamp::from_stat(
                &fstat(&file)
                    .map_err(|e| Problem::io("Cannot identify the open file", e.into()))?,
            ) != Some(self.observed)
        {
            return Err(Problem::stale("The selected file changed while reading."));
        }
        self.check_name(dir)?;
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};

    #[test]
    fn capture_and_portable_reader_agree_on_bytes_identity_and_denials() {
        let tmp = tempfile::tempdir().unwrap();
        let (_, dir) = root(tmp.path()).unwrap();
        let path = tmp.path().join("probe.ts");
        let agree = |limit, allowed| {
            let expected = read_text(&dir, "probe.ts", limit);
            assert_eq!(expected.is_ok(), allowed);
            assert_eq!(selected_text(&dir, "probe.ts", limit), expected);
        };
        for content in ["", "let π = 3.14;\r\n", &"x".repeat(FILE_CAP)] {
            fs::write(&path, content).unwrap();
            agree(content.len(), true);
        }
        agree(FILE_CAP - 1, false);
        for bytes in [&b"\xff"[..], b"line\x1b[0m"] {
            fs::write(&path, bytes).unwrap();
            agree(128, false);
        }
        fs::write(&path, "ok").unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o4644)).unwrap();
        agree(128, false);
        fs::set_permissions(&path, fs::Permissions::from_mode(0o640)).unwrap();
        let link = tmp.path().join("other.ts");
        fs::hard_link(&path, &link).unwrap();
        agree(128, false);
        fs::remove_file(&path).unwrap();
        symlink(&link, &path).unwrap();
        agree(128, false);
    }

    #[test]
    fn native_and_portable_guards_agree_on_identity_and_content_boundaries() {
        let tmp = tempfile::tempdir().unwrap();
        let (_, dir) = root(tmp.path()).unwrap();
        let one = tmp.path().join("read.py");
        let second = tmp.path().join("alias.py");
        for size in [0, 1, 16_383, 16_384, 16_385, FILE_CAP] {
            let bytes = "a".repeat(size);
            fs::write(&one, &bytes).unwrap();
            let view = read_selected(&dir, "read.py").unwrap();
            let entry = Entry {
                id: view.id,
                manifest: view.manifest,
                writable: false,
                deletion_slot: None,
            };
            let check = |valid| {
                for guard in [guard_file, portable_guard] {
                    let mut buf = [0; 16 * 1024];
                    assert_eq!(
                        guard(&dir, "read.py", &entry, &bytes, &mut buf).is_ok(),
                        valid
                    );
                }
            };
            check(true);
            if size > 0 {
                let mut changed = bytes.clone();
                changed.replace_range(size - 1.., "b");
                fs::write(&one, changed).unwrap();
                check(false);
                fs::write(&one, &bytes).unwrap();
                check(true);
            }
            fs::write(&one, format!("{bytes}x")).unwrap();
            check(false);
            fs::write(&one, &bytes).unwrap();
            fs::set_permissions(
                &one,
                fs::Permissions::from_mode(entry.manifest.mode ^ 0o100),
            )
            .unwrap();
            check(false);
            fs::set_permissions(&one, fs::Permissions::from_mode(entry.manifest.mode)).unwrap();
            fs::hard_link(&one, &second).unwrap();
            check(false);
            fs::remove_file(&second).unwrap();
            check(true);
            fs::rename(&one, &second).unwrap();
            check(false);
            symlink(&second, &one).unwrap();
            check(false);
            fs::remove_file(&one).unwrap();
            fs::write(&one, &bytes).unwrap();
            check(false);
            fs::remove_file(&second).unwrap();
        }
        for name in [".", "..", "a/b", "/etc/passwd", "AUX.ts", "read.py."] {
            assert!(Leaf::inspect(&dir, name, FILE_CAP).is_none());
        }
    }

    #[test]
    fn the_name_must_still_designate_the_read_descriptor_after_the_callback() {
        let tmp = tempfile::tempdir().unwrap();
        let (_, dir) = root(tmp.path()).unwrap();
        let one = tmp.path().join("view.ts");
        let new = tmp.path().join("update.ts");
        fs::write(&one, "same").unwrap();
        fs::write(&new, "same").unwrap();
        let leaf = Leaf::inspect(&dir, "view.ts", FILE_CAP).unwrap();
        let read = leaf.consume(&dir, |f| {
            let mut bytes = [0u8; 4];
            f.read_exact(&mut bytes).unwrap();
            fs::rename(&new, &one).unwrap();
            Ok(bytes)
        });
        assert!(read.is_err());
        assert!(
            leaf.consume(&dir, |_| -> Result<()> {
                panic!("substituted file reached consumer")
            })
            .is_err()
        );
    }
}
