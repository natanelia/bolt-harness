//! Select one guest name for each opened copy, without consulting the host.
//! The layout can change per launch. Export and edit handles always use the
//! stable copy names, including folders outside the project parent.
use super::{Files, Path, Private, Problem, Result, runner, source};
use std::sync::Arc;

type Open<'a> = (&'a Path, &'a str, &'a Arc<str>);

impl Private {
    pub(crate) fn prepare(
        &self,
        project: &Path,
        cwd: &str,
        argv: &[String],
    ) -> Result<(crate::guest::Request, Files)> {
        let opened = self
            .copies
            .iter()
            .filter(|(_, file)| file.opened)
            .map(|(path, file)| {
                (
                    path.as_path(),
                    file.name.as_str(),
                    &file.work.files[&file.local],
                )
            });
        let (files, cwd) = layout(
            project,
            cwd,
            argv.get(1).map(String::as_str).unwrap_or(""),
            opened,
        )?;
        runner::prepare(files, &cwd, argv)
    }
}

fn unavailable() -> Problem {
    Problem::partial(
        "Cannot preserve these folders in one guest. Use the inspected copy names and a copy folder as cwd.",
    )
}

// Never use the requested cwd or entry as a host path. Ordinary names are
// just relative components of entries that already passed inspection.
fn relative(path: &Path, parent: &Path) -> Result<String> {
    let path = path.strip_prefix(parent).map_err(|_| unavailable())?;
    let name = path.to_str().ok_or_else(unavailable)?;
    #[cfg(windows)]
    let name = name.replace('\\', "/");
    #[cfg(not(windows))]
    let name = name.to_owned();
    Ok(name)
}

fn layout<'a>(
    project: &Path,
    cwd: &str,
    entry: &str,
    opened: impl Iterator<Item = Open<'a>>,
) -> Result<(Files, String)> {
    let selected: Vec<_> = opened.take(runner::SOURCE_COUNT + 1).collect();
    if selected.len() > runner::SOURCE_COUNT {
        return Err(runner::limit());
    }
    if cwd.len() > 384 {
        return Err(Problem::exhausted(
            "Sandbox command exceeds the argument limit.",
        ));
    }
    // Existing callers can explicitly name project/ or folderN/ from the
    // virtual root. Reject a spelling that could select either script.
    let entry = entry.strip_prefix("./").unwrap_or(entry);
    let alias = cwd == "." && selected.iter().any(|(_, name, _)| *name == entry);
    if alias
        && selected
            .iter()
            .any(|(path, _, _)| relative(path, project).is_ok_and(|p| p == entry))
    {
        return Err(Problem::blocked(
            "Ambiguous script. Use ./ as cwd for a project path or name the copy folder.",
        ));
    }
    let preserve = !alias && (cwd == "." || cwd.starts_with("./") || cwd.starts_with("../"));
    if !preserve {
        let count = selected.len();
        let files: Files = selected
            .into_iter()
            .map(|(_, name, data)| (name.to_owned(), data.clone()))
            .collect();
        if files.len() != count {
            return Err(Problem::blocked("Ambiguous sandbox file name."));
        }
        return Ok((files, cwd.to_owned()));
    }

    // Find the closest directory that holds the project and every open copy.
    // Only the immutable inspected paths can raise this root. Neither a cwd
    // nor the script argument can request names above the projection.
    let mut parent = project.parent().ok_or_else(unavailable)?;
    for (path, _, _) in &selected {
        while !path.starts_with(parent) {
            parent = parent
                .parent()
                .filter(|p| p.file_name().is_some())
                .ok_or_else(unavailable)?;
        }
    }
    let anchor = relative(project, parent)?;
    let cwd = match cwd {
        "." | "./" => anchor,
        _ => {
            // Ascend in the private *name*, never traverse the host. Validate
            // the rest lexically, including any embedded dot components.
            let mut prefix = anchor.as_str();
            let mut rest = cwd;
            if let Some(tail) = cwd.strip_prefix("./") {
                rest = tail;
            } else {
                while let Some(tail) = rest.strip_prefix("../") {
                    if prefix.is_empty() {
                        return Err(unavailable());
                    }
                    prefix = prefix.rsplit_once('/').map_or("", |(head, _)| head);
                    rest = tail;
                }
            }
            if rest.is_empty() {
                return Err(unavailable());
            }
            if prefix.is_empty() {
                rest.to_owned()
            } else {
                format!("{prefix}/{rest}")
            }
        }
    };
    source::valid_path(&format!("{cwd}/x.c"))?;
    let mut files = Files::new();
    for (path, _, data) in selected {
        let name = relative(path, parent)?;
        if !name.contains('/') || source::valid_path(&name).is_err() {
            return Err(unavailable());
        }
        if files.insert(name, data.clone()).is_some() {
            return Err(Problem::blocked("Ambiguous sandbox file name."));
        }
    }
    Ok((files, cwd))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn project(cwd: &str, entry: &str, paths: &[(&str, &str)]) -> Result<(Files, String)> {
        // These names do not need to exist. A projection only renames
        // immutable, previously opened bytes.
        let bytes: Arc<str> = "print(23)".into();
        let (files, projected) = layout(
            Path::new("work/shop"),
            cwd,
            entry,
            paths
                .iter()
                .map(|(name, copy)| (Path::new(name), *copy, &bytes)),
        )?;
        let (task, sealed) =
            runner::prepare(files.clone(), &projected, &["python3".into(), entry.into()])?;
        assert_eq!(
            task.inputs[0][0],
            if projected.is_empty() {
                "."
            } else {
                &projected
            }
        );
        for name in files.keys() {
            assert!(Arc::ptr_eq(&sealed[name], &bytes));
        }
        Ok((files, projected))
    }

    const TREE: &[(&str, &str)] = &[
        ("work/shop/src/total.py", "project/src/total.py"),
        ("work/Billing Tools/fees/rate.py", "folder1/rate.py"),
        ("work/Billing Tools/labels/rate.py", "folder2/rate.py"),
    ];

    #[test]
    fn preserve_one_private_copy_per_open_file_in_both_directions() {
        for (cwd, entry, expected) in [
            (".", "src/total.py", "shop"),
            ("./", "src/total.py", "shop"),
            ("./src", "./total.py", "shop/src"),
            ("../Billing Tools", "fees/rate.py", "Billing Tools"),
            ("../Billing Tools/labels", "rate.py", "Billing Tools/labels"),
        ] {
            let (files, base) = project(cwd, entry, TREE).unwrap();
            assert_eq!(base, expected);
            assert_eq!(files.len(), TREE.len());
            for (name, copy) in TREE {
                assert!(files.contains_key(name.strip_prefix("work/").unwrap()));
                assert!(!files.contains_key(*copy));
            }
        }
    }

    #[test]
    fn choose_the_closest_common_folder_without_adding_ancestors_or_aliases() {
        let bytes: Arc<str> = "print(23)".into();
        let files = [
            (
                "private/group/apps/store/src/price.py",
                "project/src/price.py",
            ),
            ("private/group/apps/other/rules.py", "folder1/rules.py"),
            (
                "private/group/packages/Core Kit/rules.py",
                "folder2/rules.py",
            ),
        ];
        let opened = |cwd, entry, count| {
            let (paths, base) = layout(
                Path::new("private/group/apps/store"),
                cwd,
                entry,
                files
                    .iter()
                    .take(count)
                    .map(|(name, copy)| (Path::new(name), *copy, &bytes)),
            )?;
            let (_, sealed) =
                runner::prepare(paths.clone(), &base, &["python3".into(), entry.into()])?;
            for name in paths.keys() {
                assert!(Arc::ptr_eq(&sealed[name], &bytes));
            }
            Ok::<_, Problem>((paths, base))
        };
        for (cwd, entry, expected) in [
            (".", "src/price.py", "apps/store"),
            ("./src", "price.py", "apps/store/src"),
            ("../other", "rules.py", "apps/other"),
            ("../../packages/Core Kit", "rules.py", "packages/Core Kit"),
        ] {
            let (paths, base) = opened(cwd, entry, 3).unwrap();
            assert_eq!(base, expected);
            assert_eq!(paths.len(), 3);
            for (name, copy) in files {
                assert!(paths.contains_key(name.strip_prefix("private/group/").unwrap()));
                assert!(!paths.contains_key(copy));
            }
        }
        let (paths, base) = opened(".", "src/price.py", 2).unwrap();
        assert_eq!(base, "store");
        assert!(paths.contains_key("other/rules.py"));
        assert_eq!(paths.len(), 2);
        // A request to leave the computed layout cannot pull in a third file
        // or raise the root to create a second spelling for the same script.
        assert!(opened("../../packages/Core Kit", "rules.py", 2).is_err());
        assert!(opened("../../apps/other", "rules.py", 2).is_err());
        for cwd in [
            "../../../group/apps/other",
            "../../packages/../apps/other",
            "../../",
            ".././other",
            "..//other",
            "./../other",
        ] {
            assert!(opened(cwd, "rules.py", 3).is_err(), "{cwd}");
        }
        assert!(opened(".", "../../packages/Core Kit/rules.py", 3).is_err());
        let (aliases, base) = opened("folder2", "rules.py", 3).unwrap();
        assert_eq!(base, "folder2");
        assert!(files.iter().all(|(_, alias)| aliases.contains_key(*alias)));
    }

    #[cfg(unix)]
    #[test]
    fn unrelated_trees_never_raise_a_guest_layout_to_the_host_root() {
        let bytes: Arc<str> = "pass".into();
        let files = [
            (
                Path::new("/one/store/src/price.py"),
                "project/src/price.py",
                &bytes,
            ),
            (Path::new("/two/lib/rules.py"), "folder1/rules.py", &bytes),
        ];
        let project = Path::new("/one/store");
        assert!(layout(project, ".", "src/price.py", files.into_iter()).is_err());
        let (flat, _) = layout(project, "project", "src/price.py", files.into_iter()).unwrap();
        assert_eq!(flat.len(), 2);
        assert!(flat.contains_key("folder1/rules.py"));
    }

    #[test]
    fn existing_copy_calls_retain_their_single_flat_layout() {
        for (cwd, entry) in [
            ("project", "src/total.py"),
            ("folder2", "rate.py"),
            (".", "folder1/rate.py"),
            ("", "project/src/total.py"),
        ] {
            let (files, _) = project(cwd, entry, TREE).unwrap();
            assert_eq!(files.len(), TREE.len());
            for (_, copy) in TREE {
                assert!(files.contains_key(*copy));
            }
        }
    }

    #[test]
    fn an_ambiguous_script_never_selects_a_different_copy() {
        let paths = [
            ("work/shop/src/total.py", "project/src/total.py"),
            (
                "work/shop/project/src/total.py",
                "project/project/src/total.py",
            ),
        ];
        assert!(project(".", "project/src/total.py", &paths).is_err());
        assert!(project(".", "./project/src/total.py", &paths).is_err());
        assert!(project("./", "project/src/total.py", &paths).is_ok());
        assert!(project("project", "src/total.py", &paths).is_ok());
        let duplicate = [paths[0], ("work/shop/other.py", paths[0].1)];
        assert!(project("project", "src/total.py", &duplicate).is_err());
    }

    #[test]
    fn disallow_missing_inputs_partial_layouts_and_directory_conflicts() {
        for extra in [
            "work2/other/file.py",
            "other/file.py",
            "work/rate.py",
            "work/.hidden/rate.py",
            "work/SHOP/other.py",
            "work/shop/src/total.py",
            "work/nymcode_sandbox_driver/other.py",
            "work/shop/src/total.py/more.py",
        ] {
            let mut paths = TREE.to_vec();
            paths.push((extra, "folder3/spare.py"));
            assert!(project(".", "src/total.py", &paths).is_err(), "{extra}");
            assert!(project("project", "src/total.py", &paths).is_ok());
        }
        for (cwd, entry) in [
            (".", "src/missing.py"),
            ("./", "../Billing Tools/fees/rate.py"),
            ("../", "shop/src/total.py"),
            ("../../work/shop", "src/total.py"),
            ("../Billing Tools/../shop", "src/total.py"),
            ("../Billing Tools", "missing.py"),
            ("./src/..", "src/total.py"),
            ("./src", "/src/shop/src/total.py"),
            (".", "/work/shop/src/total.py"),
            ("../Billing Tools/", "fees/rate.py"),
        ] {
            assert!(project(cwd, entry, TREE).is_err(), "{cwd} {entry}");
        }
    }

    #[test]
    fn opening_too_many_inputs_never_builds_a_truncated_layout() {
        let bytes = Arc::from("pass");
        let one = (Path::new("work/shop/total.py"), "project/total.py", &bytes);
        for cwd in [".", "project"] {
            let result = layout(
                Path::new("work/shop"),
                cwd,
                "total.py",
                std::iter::repeat(one),
            );
            assert_eq!(result.unwrap_err(), runner::limit());
        }
    }
}
