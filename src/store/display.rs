//! One global, cosmetic preference. No per-project settings or task-state overrides.
use super::*;

const NAME: &str = "statusline.v1";
const MAX_BYTES: usize = 1024;
const DISK_LIMIT: usize = MAX_BYTES + 2; // Allow one LF or CRLF from an editor.

// The UI owns the field vocabulary and display order. This file never supplies
// rendered text, terminal sequences, commands, permissions or format strings.
fn validate(list: &str) -> Result<()> {
    if list.len() > MAX_BYTES
        || list.split(',').enumerate().any(|(index, key)| {
            index >= 48
                || key.is_empty()
                || key.len() > 32
                || (key == "off" && list != "off")
                || !key.bytes().all(|b| b.is_ascii_lowercase() || b == b'-')
        })
    {
        return Err(Problem::blocked("Invalid status line selection."));
    }
    Ok(())
}

fn decode(mut bytes: Vec<u8>) -> Result<String> {
    if bytes.last() == Some(&b'\n') {
        bytes.pop();
        if bytes.last() == Some(&b'\r') {
            bytes.pop();
        }
    }
    let list =
        String::from_utf8(bytes).map_err(|_| Problem::blocked("Invalid status line selection."))?;
    validate(&list)?;
    Ok(list)
}

/// Read once on interactive startup. A caller can fall back to its built-in
/// selection on any error. Absent preferences never initialize the store.
pub(crate) fn load(project: &Path, bare: bool) -> Result<Option<String>> {
    if bare {
        return Ok(None);
    }
    load_at(project, &default_root()?)
}

// Reject paths through the project, even when a parent symlink would
// resolve outside it. The directory-identity check still applies afterwards.
fn outside(project: &Path, location: &Path) -> Result<PathBuf> {
    let path = destination(location)?;
    let base = std::path::absolute(project).map_err(|e| Problem::io("Invalid project root", e))?;
    if path.starts_with(base) {
        return Err(Problem::blocked(
            "Display preferences must be outside the project.",
        ));
    }
    Ok(path)
}

fn load_at(project: &Path, location: &Path) -> Result<Option<String>> {
    let path = outside(project, location)?;
    if !path
        .try_exists()
        .map_err(|e| Problem::io("Cannot inspect display preferences", e))?
    {
        return Ok(None);
    }
    let (location, dir) = root(&path)?;
    // Check the directory, including aliased ancestors, before probing NAME.
    excludes(Some(project), &location, &dir)?;
    private(&dir)?;
    retention::bytes(&dir, NAME, DISK_LIMIT)?
        .map(decode)
        .transpose()
}

/// Only explicit selection changes write to disk. Changes remain useful in
/// memory if persistence is unavailable.
pub(crate) fn save(project: &Path, bare: bool, list: &str) -> Result<()> {
    if bare {
        return Err(Problem::blocked(
            "Bare mode keeps display changes in this session.",
        ));
    }
    save_at(project, &default_root()?, list)
}

fn save_at(project: &Path, location: &Path, list: &str) -> Result<()> {
    validate(list)?;
    let path = outside(project, location)?;
    let store = Store::open(Some(&path), Some(project), true)?;
    let dir = &store.dir;
    if retention::exists(dir, NAME)? {
        crate::source::checked_leaf(dir, NAME, DISK_LIMIT)?;
    }
    let tmp = format!("statusline-{}.tmp", id()?);
    let mut file = create_file(dir, &tmp, false)?;
    let staged = file
        .write_all(list.as_bytes())
        .and_then(|()| file.sync_all());
    drop(file);
    if let Err(e) = staged.and_then(|()| dir.rename(&tmp, dir, NAME)) {
        let _ = dir.remove_file(&tmp);
        return Err(Problem::io("Cannot save the status line", e));
    }
    sync_dir(dir)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn list_format_and_limits() {
        for key in ["off", "model,working-directory", &["a"; 48].join(",")] {
            for ending in ["", "\n", "\r\n"] {
                assert_eq!(decode(format!("{key}{ending}").into_bytes()).unwrap(), key);
            }
        }
        let full = format!("{}b", format!("{},", "a".repeat(32)).repeat(31));
        assert_eq!(full.len(), MAX_BYTES);
        assert!(validate(&full).is_ok());
        assert!(validate(&(full + "c")).is_err());
        assert!(validate(&"a".repeat(33)).is_err());
        assert!(validate(&["a"; 49].join(",")).is_err());
        for bad in [
            "", "a,", ",a", "a,,b", "off,a", "a,off", "a b", "A", "a1", "a_b", "é", "\x1b", "a\n",
        ] {
            assert!(validate(bad).is_err());
        }
        assert!(decode(b"a\n\n".to_vec()).is_err());
        assert!(decode(b"a\r".to_vec()).is_err());
        assert!(decode(vec![255]).is_err());
    }

    #[test]
    fn preference_is_optional_private_and_replaceable() {
        let temp = tempfile::tempdir().unwrap();
        let project = temp.path().join("project");
        let state = temp.path().join("state");
        fs::create_dir(&project).unwrap();
        assert!(load(&project, true).unwrap().is_none());
        assert!(save(&project, true, "off").is_err());
        assert!(load_at(&project, &state).unwrap().is_none());
        assert!(save_at(&project, &state, "bad\n").is_err());
        assert!(!state.exists());
        for selection in ["model,project", "off"] {
            save_at(&project, &state, selection).unwrap();
            assert_eq!(
                load_at(&project, &state).unwrap().as_deref(),
                Some(selection)
            );
            assert_eq!(fs::read_dir(&state).unwrap().count(), 1);
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(state.join(NAME)).unwrap().permissions().mode();
            assert_eq!(mode & 0o077, 0);
        }
    }

    #[test]
    fn project_or_linked_preferences_are_rejected() {
        let temp = tempfile::tempdir().unwrap();
        let project = temp.path().join("project");
        let state = temp.path().join("state");
        fs::create_dir(&project).unwrap();
        assert!(save_at(&project, &project.join("prefs"), "off").is_err());
        assert!(!project.join("prefs").exists());
        // A private directory inside the project must fail before even
        // looking for a missing preference file.
        fs::create_dir(project.join("prefs")).unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::{PermissionsExt, symlink};
            fs::set_permissions(project.join("prefs"), fs::Permissions::from_mode(0o700)).unwrap();
            let alias = temp.path().join("alias");
            symlink(&project, &alias).unwrap();
            assert!(load_at(&project, &alias.join("prefs")).is_err());
            let redirect = project.join("out");
            symlink(temp.path(), &redirect).unwrap();
            assert!(load_at(&project, &redirect.join("state")).is_err());
            assert!(save_at(&project, &redirect.join("state"), "off").is_err());
            assert!(!state.exists());
        }
        assert!(load_at(&project, &project.join("prefs")).is_err());
        save_at(&project, &state, "model").unwrap();
        fs::hard_link(state.join(NAME), project.join("copy")).unwrap();
        assert!(load_at(&project, &state).is_err());
        assert!(save_at(&project, &state, "off").is_err());
        assert_eq!(fs::read(state.join(NAME)).unwrap(), b"model");
    }
}
