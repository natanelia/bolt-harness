//! One static row in the native terminal. Resolve values at turn boundaries.
//! Key events do not format telemetry, touch files or wake a background task.
use std::fmt::Write;
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

pub fn status_line(items: &[String], cols: usize, color: bool) -> String {
    let limit = cols.saturating_sub(3).min(158);
    if limit < 2 || items.is_empty() {
        return String::new();
    }
    let mut out = String::with_capacity(limit + 28);
    let mut used = 0;
    for item in items {
        if item.is_empty() || !item.chars().all(super::safe) || item.len() > 1024 {
            continue;
        }
        let separator = if used == 0 { 0 } else { 3 };
        let w = item.width();
        if w == 0 {
            continue;
        }
        if used + separator + w > limit {
            if item == "? shortcuts" && used > 0 {
                break;
            }
            if used == 0 {
                out.push_str("  ");
                if color {
                    out.push_str("\x1b[2m");
                }
                for g in item.graphemes(true) {
                    let n = g.width();
                    if used + n >= limit {
                        break;
                    }
                    out.push_str(g);
                    used += n;
                }
                out.push('…');
            } else if used + 2 <= limit {
                out.push_str(" …");
            }
            break;
        }
        if used == 0 {
            out.push_str("  ");
            if color {
                out.push_str("\x1b[2m");
            }
        } else if item == "? shortcuts" && items.last().is_some_and(|last| last == item) {
            let _ = write!(out, "{:width$}", "", width = limit - used - w);
        } else {
            out.push_str(" · ");
        }
        out.push_str(item);
        used += separator + w;
    }
    if color && !out.is_empty() {
        out.push_str("\x1b[0m");
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn a_single_status_line_keeps_order_and_cell_boundaries() {
        let mut items = vec![
            "my-branch".to_owned(),
            "编辑器".to_owned(),
            "Ready".to_owned(),
        ];
        assert_eq!(
            status_line(&items, 80, false),
            "  my-branch · 编辑器 · Ready"
        );
        assert_eq!(status_line(&items, 17, false), "  my-branch …");
        items.swap(0, 1);
        assert_eq!(status_line(&items, 7, false), "  编…");
        items.push("? shortcuts".to_string());
        for cols in 6..180 {
            let s = status_line(&items, cols, false);
            assert!(s.width() < cols && s.lines().count() == 1);
        }
        assert!(status_line(&[], 40, true).is_empty());
        assert!(status_line(&["\x1b[2J".to_owned(), "bad\nfield".into()], 60, true).is_empty());
    }
}
