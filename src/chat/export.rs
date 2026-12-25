//! A separate one-use input path for an inert, verified package. A model
//! reply, command submission or previous prompt cannot supply the response.
use super::*;
use crate::{policy::Right, store};
use serde_json::json;
use std::path::Path;

impl Session {
    pub(super) fn export_reviewed(
        &self,
        task: &str,
        path: &Path,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        ui.bind(task);
        clock.guard()?;
        let (project, _) = source::root(&self.setup.scope.base)?;
        clock
            .limits
            .permit(Some(&project), &[Right::Read, Right::Export])?;
        let db = store::Store::open(self.state.as_deref(), Some(&project), false)?;
        let r = db.read(task)?;
        if r.scope.root != project
            || r.status != Status::Verified
            || r.limits.policy_id != clock.limits.policy_id
        {
            return Err(Problem::blocked(
                "Select a verified patch in this project under the current policy with /review TASK_ID.",
            ));
        }
        let result = store::review_export(&r, path, clock, |destination, seal| {
            let grade = r.grade(false)?;
            let impact = r
                .impact()?
                .ok_or_else(|| Problem::blocked("No private change to export."))?;
            let feedback = db.feedback(&r)?;
            ui.progress("behavior", json!(&grade), &crate::ui::witness(&grade))?;
            ui.diff(&r.patch)?;
            impact.show(ui)?;
            let reviewed = feedback
                .as_ref()
                .and_then(|row| row["action"].as_str())
                .unwrap_or("pending");
            let exact = destination
                .to_str()
                .ok_or_else(|| Problem::blocked("Choose a UTF-8 path."))?;
            if exact.chars().any(char::is_control) {
                return Err(Problem::blocked(
                    "Choose a destination without control characters.",
                ));
            }
            ui.progress("export", json!({}), &format!(
                "Verified patch · {}/{} passed · human review {reviewed}\n  Task         {task}\n  Revision     {}\n  Destination  {exact}\n  Package      {seal}\n  Files        patch, inverse, manifests and receipt · checkout untouched",
                grade.passed, grade.total, r.revision))?;
            ui.confirm_notice(clock)?;
            confirm(ui, clock, self.plain)?;
            if db.feedback(&r)? != feedback || db.read(task)? != r {
                return Err(Problem::stale(
                    "The receipt or review changed during confirmation.",
                ));
            }
            clock
                .limits
                .permit(Some(&project), &[Right::Read, Right::Export])
        })?;
        ui.answer(
            &format!("Exported verified patch and inverse · checkout untouched\n  Seal      {}\n  Read back with bh verify-export {task} --dir DIR", result.seal),
            json!({"seal":result.seal,"host_changes":false}),
        )
    }
}

fn cancelled() -> Problem {
    Problem::new(Status::Cancelled, "Export cancelled. Nothing written.")
}

fn confirm(ui: &mut Ui, clock: &Clock, plain: bool) -> Result<()> {
    let _exclusive = terminal::INPUT.lock().map_err(|_| cancelled())?;
    clock.guard()?;
    let _mode =
        terminal::Mode::enter().map_err(|e| Problem::io("Cannot start a fresh confirmation", e))?;
    // Mode entry flushes pending input. Issue a new challenge only after
    // the entire review has been delivered and the normal editor is gone.
    let id = store::id()?;
    let challenge = &id[..8];
    let prefix = if plain { "" } else { "\x1b[?2004h" };
    let answer = (|| {
        ui.event("confirm", json!({}), &format!(
            "{prefix}  Confirm     Type {challenge} and press Enter. Ctrl+C cancels. Pasting is disabled."
        ))?;
        ui.confirm_notice(clock)?;
        let mut next = challenge.bytes();
        loop {
            clock.guard()?;
            if !terminal::ready(50).map_err(|_| cancelled())? {
                continue;
            }
            let Some(byte) = key()? else { continue };
            match (next.next(), byte) {
                (Some(expected), typed) if typed == expected => (),
                (None, b'\r' | b'\n') => return clock.guard(),
                _ => return Err(cancelled()),
            }
        }
    })();
    if !plain {
        ui.event("end_confirmation", json!({}), "\x1b[?2004l")?;
    }
    answer
}

#[cfg(unix)]
fn key() -> Result<Option<u8>> {
    let mut bytes = [0; 32];
    match terminal::read(&mut bytes) {
        Ok(1) => Ok(Some(bytes[0])),
        _ => Err(cancelled()),
    }
}

#[cfg(windows)]
fn key() -> Result<Option<u8>> {
    use windows_sys::Win32::System::Console::*;
    let mut events = [INPUT_RECORD::default(); 32];
    let mut count = 0;
    // SAFETY: terminal readiness was signaled. The exclusive input lease
    // prevents a competing read. Only initialized key records are inspected.
    unsafe {
        let input = GetStdHandle(STD_INPUT_HANDLE);
        if ReadConsoleInputW(input, events.as_mut_ptr(), events.len() as u32, &mut count) == 0 {
            return Err(cancelled());
        }
        let mut key = None;
        for event in &events[..count as usize] {
            if event.EventType as u32 == KEY_EVENT {
                let pressed = event.Event.KeyEvent;
                if pressed.bKeyDown == 0 || pressed.uChar.UnicodeChar == 0 {
                    continue;
                }
                if key.is_some() || pressed.wRepeatCount != 1 {
                    return Err(cancelled());
                }
                key = Some(u8::try_from(pressed.uChar.UnicodeChar).map_err(|_| cancelled())?);
            }
        }
        Ok(key)
    }
}
