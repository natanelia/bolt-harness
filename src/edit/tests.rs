use super::*;

fn fragments() -> Vec<Files> {
    // All sequences of zero through five lines from a two-line alphabet.
    // Include a separate family with CRLF, non-ASCII and no final newline.
    let mut cases = Vec::new();
    for (a, b, tail) in [("\n", "same\n", ""), ("\r\n", "π\r\n", "tail")] {
        for size in 0..=5 {
            for bits in 0..(1 << size) {
                let mut text = String::new();
                for i in 0..size {
                    text.push_str(if bits & (1 << i) == 0 { a } else { b });
                }
                text.push_str(tail);
                cases.push(Files::from([("view.ts".to_owned(), text.into())]));
            }
        }
    }
    cases
}

#[test]
fn ordered_repeated_line_pairs_round_trip_exactly() {
    let root = tempfile::tempdir().unwrap();
    std::fs::write(root.path().join("view.ts"), "same\n").unwrap();
    let mut grant = source::Approval::default();
    grant.add("file", "view.ts").unwrap();
    // Exercise just the codec. One stable regular-file grant supplies both
    // path headers. Version and live source checks run in the CLI suite.
    let scope = Scope::seal(root.path(), &grant).unwrap().0;
    let cases = fragments();
    let mut count = 0;
    for a in &cases {
        for b in &cases {
            if a == b {
                continue;
            }
            let patch = diff(&scope, a, b).unwrap();
            let actual = apply(&scope, a, &patch)
                .unwrap_or_else(|e| panic!("{a:?} -> {b:?}\n{patch}\n{e:?}"));
            assert_eq!(actual, *b, "{patch}");
            let restored = parse(&scope, b, &patch, Direction::RecoverBase).unwrap();
            assert_eq!(restored, *a, "{patch}");
            count += 1;
        }
    }
    assert_eq!(count, 15_750);
}

#[test]
fn patch_limit_is_global_and_stops_before_an_oversized_append() {
    use std::fmt::Write;
    let mut output = "x".repeat(PATCH_CAP - 2);
    let mut dst = PatchWriter(&mut output);
    dst.write_str("π").unwrap();
    assert!(dst.write_str("!").is_err());
    assert_eq!(output.len(), PATCH_CAP);
    assert!(output.ends_with('π'));
}

#[test]
fn single_replacement_preserves_context_across_block_and_utf8_boundaries() {
    for size in [0, 1, 62, 63, 64, 65, 127, 128, 192, 4096] {
        let prefix = "x".repeat(size);
        let old = format!("{prefix}é\r\n");
        let new = format!("{prefix}è\r\n");
        let mut patch = String::new();
        render_file(&mut patch, "a/f", "b/f", &old, &new).unwrap();
        assert_eq!(
            patch,
            format!("--- a/f\n+++ b/f\n@@ -1 +1 @@\n-{old}+{new}")
        );
    }

    let prefix = "discard\n1\n2\n3\n";
    let a = format!("{prefix}old\nA\nB\nC\noutside");
    let b = format!("{prefix}new\nA\nB\nC\noutside");
    let mut patch = String::new();
    render_file(&mut patch, "a/f", "b/f", &a, &b).unwrap();
    assert_eq!(
        patch,
        "--- a/f\n+++ b/f\n@@ -2,7 +2,7 @@\n 1\n 2\n 3\n-old\n+new\n A\n B\n C\n"
    );

    for (old, new) in [("", "new\n"), ("t\n", "t\nextra"), ("a\nb\n", "new\nb!\n")] {
        assert!(line::Replacement::find(old, new).is_none());
        assert!(line::Replacement::find(new, old).is_none());
    }
}

#[test]
fn skipped_lines_match_byte_boundaries_even_inside_utf8_blocks() {
    for text in [
        String::new(),
        "x".repeat(FILE_CAP),
        "\n".repeat(FILE_CAP),
        "αβγ\r\n".repeat(8192) + "終",
        "Ж".repeat(2047) + "abc\n" + &"ab\n".repeat(4096),
        "0".repeat(4095) + "界" + &"n\n".repeat(8000),
    ] {
        let breaks: Vec<usize> = std::iter::once(0)
            .chain(text.match_indices('\n').map(|(offset, _)| offset + 1))
            .collect();
        let probes = (0..breaks.len()).step_by(401).chain([
            1,
            2,
            3,
            127,
            128,
            129,
            4095,
            4096,
            4097,
            8192,
            8193,
            breaks.len() - 1,
            breaks.len(),
            breaks.len() + 1,
            usize::MAX,
        ]);
        for skip in probes {
            assert_eq!(line::after_breaks(&text, skip), breaks.get(skip).copied());
        }
    }
}
