//! Tab shows a temporary, local list. Its producer owns all lookup policy.
//! No selection can submit a line or turn file names into terminal input.
use super::{CAP, Editor, safe};
use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
    mpsc::{Receiver, SyncSender, TryRecvError, sync_channel},
};
use unicode_width::{UnicodeWidthChar, UnicodeWidthStr};

/// The replacement covers the tail of the draft starting at this byte.
/// Each item supplies a short label and the complete replacement text.
pub struct Choices {
    pub start: usize,
    pub items: Vec<(String, String)>,
    pub more: bool,
}

pub type Answer = Result<Choices, &'static str>;

pub struct Pending {
    cancel: Arc<AtomicBool>,
    ready: Receiver<Answer>,
    #[cfg(unix)]
    notice: Option<std::io::PipeReader>,
}

// Consume the only sender on completion. No bytes, paths or secrets
// travel through the pipe. EOF wakes the terminal even on a worker panic.
pub struct Reply {
    tx: SyncSender<Answer>,
    #[cfg(unix)]
    _notify: Option<std::io::PipeWriter>,
}

impl Reply {
    pub fn try_send(self, value: Answer) -> Result<(), std::sync::mpsc::TrySendError<Answer>> {
        self.tx.try_send(value)
    }
}

impl Pending {
    pub fn channel() -> (Self, Arc<AtomicBool>, Reply) {
        let (tx, ready) = sync_channel(1);
        #[cfg(unix)]
        let (notice, notify) = std::io::pipe()
            .map(|(read, write)| (Some(read), Some(write)))
            .unwrap_or_default();
        let cancel = Arc::new(AtomicBool::new(false));
        (
            Self {
                cancel: cancel.clone(),
                ready,
                #[cfg(unix)]
                notice,
            },
            cancel,
            Reply {
                tx,
                #[cfg(unix)]
                _notify: notify,
            },
        )
    }

    pub fn unavailable(note: &'static str) -> Self {
        let (request, _, tx) = Self::channel();
        let _ = tx.try_send(Err(note));
        request
    }
}

impl Drop for Pending {
    fn drop(&mut self) {
        self.cancel.store(true, Ordering::Release);
    }
}

pub(super) enum Menu {
    Waiting(Pending),
    Choose(Choices, usize),
    Note(&'static str),
}

impl Menu {
    fn resolve(&mut self, draft: &str) -> bool {
        let Self::Waiting(request) = self else {
            return false;
        };
        let answer = match request.ready.try_recv() {
            Ok(value) => value,
            Err(TryRecvError::Empty) => return false,
            Err(TryRecvError::Disconnected) => Err("Names unavailable"),
        };
        *self = match answer {
            Ok(list)
                if draft.is_char_boundary(list.start)
                    && (1..=8).contains(&list.items.len())
                    && list.items.iter().all(|(label, text)| {
                        !label.is_empty()
                            && !text.is_empty()
                            && label.len() <= 256
                            && list.start + text.len() <= CAP
                            && label.chars().all(safe)
                            && text.chars().all(safe)
                            && crate::safe_text(label).is_ok()
                            && crate::safe_text(text).is_ok()
                    }) =>
            {
                Self::Choose(list, 0)
            }
            Err(note) if note.chars().all(safe) => Self::Note(note),
            _ => Self::Note("No matching names"),
        };
        true
    }

    pub(super) fn render(&self, out: &mut String, cols: usize, rows: usize, color: bool) -> usize {
        if rows == 0 {
            return 0;
        }
        // Keep the rightmost cell free, including on narrow terminals.
        let width = cols.saturating_sub(3);
        let write = |out: &mut String, text: &str, active: bool| {
            if color {
                out.push_str(if active { "\x1b[1;38;5;75m" } else { "\x1b[2m" });
            }
            out.push_str(if active { "› " } else { "  " });
            if text.width() <= width {
                out.push_str(text);
            } else {
                let mut used = 1;
                for c in text.chars() {
                    used += c.width().unwrap_or(0);
                    if used > width {
                        break;
                    }
                    out.push(c);
                }
                out.push('…');
            }
            if color {
                out.push_str("\x1b[0m");
            }
        };
        let Self::Choose(choices, selected) = self else {
            let msg = match self {
                Self::Note(message) => message,
                _ => "Looking up names…",
            };
            write(out, msg, false);
            return 1;
        };
        let count = choices.items.len();
        let show_tip = rows >= 2;
        let limit = count.min((rows - usize::from(show_tip)).min(5));
        let first = selected.saturating_sub(limit / 2).min(count - limit);
        for (i, (label, _)) in choices.items.iter().enumerate().skip(first).take(limit) {
            if i != first {
                out.push_str("\r\n");
            }
            write(out, label, i == *selected);
        }
        if show_tip {
            out.push_str("\r\n");
            let tip = if choices.more {
                "Type more to narrow"
            } else if width >= 32 {
                "↑↓ choose   Tab fill   Esc close"
            } else {
                "↑↓ choose  Tab fill"
            };
            write(out, tip, false);
        }
        limit + usize::from(show_tip)
    }
}

impl Editor {
    pub(super) fn resize_with_names(&mut self, size: (usize, usize)) {
        self.composer.resize(size);
        // Dropping the menu altogether could turn a queued Enter into
        // a submit of a partial path. Release the lookup and all names,
        // but leave the normal one-key dismissal in place.
        if self.composer.small
            && let Some(menu) = self.names.as_deref_mut()
        {
            *menu = Menu::Note("Lookup closed · Esc to dismiss");
        }
    }

    pub(super) fn cancel_names(&mut self) -> bool {
        self.names.take().is_some()
    }

    pub(super) fn navigate_names(&mut self, down: bool) -> bool {
        let Some(menu) = self.names.as_deref_mut() else {
            return false;
        };
        if let Menu::Choose(choices, index) = menu {
            let n = choices.items.len();
            *index = if down {
                (*index + 1) % n
            } else {
                (*index + n - 1) % n
            };
        }
        true
    }

    pub(super) fn refresh_names(&mut self) -> bool {
        self.names
            .as_deref_mut()
            .is_some_and(|menu| menu.resolve(&self.draft))
    }

    pub(super) fn input_ready(&self, single_esc: bool) -> std::io::Result<bool> {
        use crate::terminal;
        // Preserve the escape-sequence timeout even when a reply arrives.
        if single_esc {
            return terminal::ready(32);
        }
        #[cfg(unix)]
        if let Some(Menu::Waiting(pending)) = self.names.as_deref()
            && let Some(pipe) = &pending.notice
        {
            use std::os::fd::AsFd;
            return terminal::input_or_notice(80, Some(pipe.as_fd()));
        }
        // Windows and Unix with no spare descriptors still render from
        // the bounded reply. Never allocate an idle pipe or polling task.
        terminal::ready(if self.waiting() { 8 } else { 80 })
    }

    pub(super) fn waiting(&self) -> bool {
        matches!(self.names.as_deref(), Some(Menu::Waiting(_)))
    }

    pub(super) fn request_names(
        &mut self,
        request: &mut dyn FnMut(&str) -> Option<Pending>,
    ) -> bool {
        if self.names.is_some()
            || self.cursor != self.draft.len()
            || self.overflow
            || !self.composer.enabled()
            || self.composer.small
            || !self.escape.is_empty()
            || !self.utf8.is_empty()
            || self.paste.is_some()
            || !self.draft.contains('@')
        {
            return false;
        }
        let Some(pending) = request(&self.draft) else {
            return false;
        };
        // Even an immediate reply must wait for a frame. Otherwise a
        // trailing Enter from this same read could fill an unseen name.
        self.names = Some(Box::new(Menu::Waiting(pending)));
        true
    }

    // Tab and Enter only change the draft. A key pressed while waiting
    // cannot submit a partial path or select an entry that was never shown.
    pub(super) fn fill_name(&mut self) -> bool {
        let Some(menu) = self.names.take() else {
            return false;
        };
        if let Menu::Choose(list, index) = *menu {
            self.draft.truncate(list.start);
            self.draft.push_str(&list.items[index].1);
            self.cursor = self.draft.len();
            self.refilter();
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::editor::{Input, frame::Frame};

    fn composer() -> Editor {
        let mut e = Editor::interactive(&[("view", "Read allowed lines")], false);
        for b in b"check @../ra" {
            e.key(*b);
        }
        e
    }

    fn two() -> Choices {
        Choices {
            start: 6,
            items: vec![
                ("range".into(), "@../range".into()),
                ("rates.py".into(), "@../rates.py".into()),
            ],
            more: false,
        }
    }

    fn load(e: &mut Editor, result: Answer) {
        let (job, _, signal) = Pending::channel();
        assert!(signal.try_send(result).is_ok());
        let mut job = Some(job);
        assert!(e.request_names(&mut |_| job.take()));
        assert!(e.waiting());
        assert!(e.refresh_names());
    }

    #[test]
    fn queued_fill_cannot_choose_an_immediate_reply_before_render() {
        for key in *b"\r\t" {
            let mut e = composer();
            let (job, _, signal) = Pending::channel();
            assert!(signal.try_send(Ok(two())).is_ok());
            let mut job = Some(job);
            assert!(e.request_names(&mut |_| job.take()));
            assert_eq!(e.key(key), None);
            assert!(e.names.is_none());
            assert_eq!(e.draft, "check @../ra");
            assert!(!e.refresh_names());
        }
    }

    #[test]
    fn tiny_resize_cannot_select_a_hidden_name_or_submit_an_unfinished_path() {
        for size in [(21, 50), (80, 5)] {
            for ready in [false, true] {
                for key in *b"\r\t" {
                    let mut e = composer();
                    let (job, cancel, signal) = Pending::channel();
                    let mut job = Some(job);
                    assert!(e.request_names(&mut |_| job.take()));
                    if ready {
                        assert!(signal.try_send(Ok(two())).is_ok());
                        assert!(e.refresh_names());
                    }
                    e.resize_with_names(size);
                    assert!(cancel.load(Ordering::Acquire));
                    assert!(!e.refresh_names());
                    assert_eq!(e.key(key), None);
                    assert!(e.names.is_none());
                    assert_eq!(e.draft, "check @../ra");
                    e.resize_with_names((80, 24));
                    assert_eq!(e.key(b'x'), None);
                    assert_eq!(e.draft, "check @../rax");
                }
            }
        }
    }

    #[cfg(unix)]
    #[test]
    fn completion_and_worker_exit_both_close_the_notification_pipe_without_data() {
        use std::io::Read;
        for posted in [false, true] {
            let (mut job, _, reply) = Pending::channel();
            if posted {
                assert!(reply.try_send(Ok(two())).is_ok());
            } else {
                drop(reply);
            }
            let mut byte = [0];
            assert_eq!(job.notice.as_mut().unwrap().read(&mut byte).unwrap(), 0);
            let mut menu = Menu::Waiting(job);
            assert!(menu.resolve("check @../ra"));
            assert_eq!(matches!(menu, Menu::Choose(_, _)), posted);
        }
    }

    #[test]
    fn no_descriptor_fallback_still_accepts_a_complete_reply() {
        let (job, _, reply) = Pending::channel();
        #[cfg(unix)]
        let job = {
            let mut job = job;
            job.notice = None;
            job
        };
        assert!(reply.try_send(Ok(two())).is_ok());
        let mut menu = Menu::Waiting(job);
        assert!(menu.resolve("check @../ra"));
        assert!(matches!(menu, Menu::Choose(_, _)));
    }

    #[test]
    fn fill_requires_a_separate_submit_and_only_replaces_the_path() {
        for key in *b"\t\r" {
            let mut e = composer();
            load(&mut e, Ok(two()));
            for b in b"\x1b[B" {
                assert_eq!(e.key(*b), None);
            }
            assert_eq!(e.key(key), None);
            assert_eq!(e.draft, "check @../rates.py");
            assert_eq!(e.cursor, e.draft.len());
            assert!(e.names.is_none());
            assert_eq!(
                e.key(b'\r'),
                Some(Input::Submit("check @../rates.py".into()))
            );
        }
    }

    #[test]
    fn stale_replies_are_unobservable_and_do_not_submit_a_partial_reference() {
        for key in [b'x', b'\t', b'\r', 3, 21, 127] {
            let mut e = composer();
            let (job, cancel, signal) = Pending::channel();
            let mut job = Some(job);
            assert!(e.request_names(&mut |_| job.take()));
            assert!(e.waiting());
            assert!(!e.refresh_names());
            assert_ne!(e.key(key), Some(Input::Submit("check @../ra".into())));
            assert!(cancel.load(Ordering::Acquire));
            assert!(signal.try_send(Ok(two())).is_err());
            assert!(!e.refresh_names());
            assert!(e.names.is_none());
            if key == b'x' {
                assert_eq!(e.draft, "check @../rax");
            }
        }
    }

    #[test]
    fn no_lookup_on_paste_or_away_from_the_end() {
        let mut e = composer();
        for b in b"\x1b[200~" {
            e.key(*b);
        }
        assert!(!e.request_names(&mut |_| panic!("paste started a worker")));
        for b in b"\t\x1b[201~\x1b[D" {
            e.key(*b);
        }
        assert_eq!(e.draft, "check @../ra ");
        assert!(!e.request_names(&mut |_| panic!("mid-draft lookup")));
        assert!(e.names.is_none());
    }

    #[test]
    fn refuse_invalid_or_oversized_replacements_without_mutating_input() {
        for (start, label, text) in [
            (6, "unsafe\u{202e}", "x".into()),
            (6, "name", format!("@../{}", "a".repeat(CAP))),
            (6, "name", "x\n/exit".into()),
            (999, "name", "foo".into()),
        ] {
            let mut e = composer();
            load(
                &mut e,
                Ok(Choices {
                    start,
                    items: vec![(label.into(), text)],
                    more: false,
                }),
            );
            assert!(matches!(e.names.as_deref(), Some(Menu::Note(_))));
            assert_eq!(e.key(b'\r'), None);
            assert_eq!(e.draft, "check @../ra");
        }
    }

    #[test]
    fn redraw_clips_labels_and_does_not_retain_names_on_dismissal() {
        let mut e = composer();
        let mut list = two();
        list.items[0].0 = "界".repeat(75);
        load(&mut e, Ok(list));
        for width in [22, 32, 40, 60, 80, 113] {
            for rows in 0..=9 {
                let mut text = String::new();
                let used = e
                    .names
                    .as_ref()
                    .unwrap()
                    .render(&mut text, width, rows, false);
                assert!(used <= rows && text.lines().count() == used);
                assert!(text.lines().all(|s| s.width() < width));
            }
        }
        let mut frame = Frame::default();
        assert!(
            e.render("nymcode", (40, 14), &mut frame)
                .contains("rates.py")
        );
        assert!(e.incremental(b"x", (40, 14), &mut frame).is_none());
        assert!(e.dismiss_panel());
        let next = e.render("nymcode", (40, 14), &mut frame);
        assert!(next.contains("\x1b[J") && !next.contains("rates.py"));
    }
}
