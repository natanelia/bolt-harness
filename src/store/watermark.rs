//! Read-only control recovery. A durable sequence is distinct from the
//! stream sequence, which can include progress with no durable consequence.
use super::*;
use crate::{policy::Right, ui::Ui};

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ManagedRoot {
    root: PathBuf,
    policy: String,
}
impl ManagedRoot {
    pub(super) fn from_receipt(r: &Receipt) -> Option<Self> {
        r.limits.policy_id.as_ref().map(|policy| Self {
            root: r.scope.root.clone(),
            policy: policy.clone(),
        })
    }
}

/// Only an incomplete frame whose available header bytes agree with the
/// expected chain can be reported as truncated. A complete, bad CRC is
/// corruption. Neither form can establish delivery.
pub(super) fn truncated(data: &[u8], seq: u32, previous: &[u8; 32]) -> bool {
    if data.is_empty() {
        return false;
    }
    let n = data.len().min(4);
    if data[..n] != MAGIC[..n] {
        return false;
    }
    if data.len() <= 4 {
        return true;
    }
    let n = data.len().min(8) - 4;
    if data[4..4 + n] != seq.to_le_bytes()[..n] {
        return false;
    }
    if data.len() < 12 {
        return true;
    }
    let length = u32::from_le_bytes(data[8..12].try_into().unwrap()) as usize;
    let n = data.len().min(HEADER) - 12;
    length > 0
        && length <= FRAME_LIMIT
        && data.len() < HEADER + length + 4
        && data[12..12 + n] == previous[..n]
}

impl Store {
    pub fn recover(&self, id: &str, after: u32, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        if !valid_hex(id, 32) {
            return Err(Problem::blocked("Use the full task ID."));
        }
        clock.guard()?;
        let mut watermark = 0u32;
        let mut guard = None;
        let mut rows = Vec::new();
        let mut revision = String::new();
        let mut outstanding = None;
        let mut launcher = None;
        let mut next = after;
        let mut lines = String::new();
        let replay = self.read_records(id, |record| {
            watermark += 1;
            let kind = match record {
                Record::Start {
                    guard: binding,
                    base,
                    ..
                } => {
                    guard = binding.clone();
                    revision = base.clone();
                    "start"
                }
                Record::Launcher { lease } => {
                    launcher = Some(lease.effect.clone());
                    "launcher"
                }
                Record::Retired { .. } => {
                    launcher = None;
                    "retired"
                }
                Record::Intent {
                    operation,
                    effect,
                    reservation,
                    ..
                } => {
                    outstanding = Some(json!({"operation":operation,"effect":effect,
                        "reserved_microusd":reservation.as_ref().map(|item| item.reserved_microusd)}));
                    "intent"
                }
                Record::GuestMember { .. } => "guest_member",
                Record::Settled { .. } => {
                    outstanding = None;
                    "settled"
                }
                Record::Check { .. } => "check",
                Record::Revision { revision: id, .. } => {
                    revision = id.clone();
                    "revision"
                }
                Record::Prepared { .. } => "prepared",
                Record::Delivery { .. } => "delivery",
                Record::Withheld { .. } => "withheld",
                Record::Installing { .. } => "installing",
                Record::Installed { .. } => "installed",
            };
            if watermark <= after || rows.len() >= 32 {
                return;
            }
            let mut row = json!({"sequence":watermark,"kind":kind,"revision":revision});
            if let Record::Intent { effect, .. } | Record::Settled { effect, .. } = record {
                row["effect"] = json!(effect);
            }
            if let Record::Launcher { lease } = record {
                row["effect"] = json!(lease.effect);
            }
            if let Record::Retired { effect } = record {
                row["effect"] = json!(effect);
            }
            if let Record::GuestMember { effect, index, .. } = record {
                row["effect"] = json!(effect);
                row["index"] = json!(index);
            }
            if let Record::Intent { operation, .. } = record {
                row["operation"] = json!(operation);
            }
            if let Record::Check { evidence, host_rejection, stopped_after,retry_test, .. } = record {
                row["evidence_digest"] = json!(evidence);
                if let Some(test)=retry_test {
                    row["retry_test"] = json!(test);
                }
                if let Some(n) = stopped_after {
                    row["stopped_after"] = json!(n);
                }
                if *host_rejection {
                    row["host_rejection"] = json!(true);
                }
            }
            rows.push(row);
            next = watermark;
            lines.push_str(&format!("\n  {watermark:>3}  {kind:<10} {revision}"));
        })?;
        if guard.as_ref().map(|g| &g.policy) != clock.limits.policy_id.as_ref() {
            return Err(Problem::blocked("The task belongs to a different policy."));
        }
        clock
            .limits
            .permit(guard.as_ref().map(|g| g.root.as_path()), &[Right::Read])?;
        if after > watermark {
            return Err(Problem::recovery(
                "The requested sequence is beyond the last intact record. Retain the previous state.",
            ));
        }
        let (state, recorded, blocked) = match replay {
            Replay::Complete(r, _) => {
                r.authority()?;
                if r.host.is_none() && outstanding.is_none() {
                    outstanding =
                        Some(json!({"operation":"install","effect":id,"reserved_microusd":null}));
                }
                (
                    "complete",
                    Some(r.status),
                    r.status == Status::Unresolved || r.outstanding(),
                )
            }
            Replay::Prefix { torn, .. } => {
                (if torn { "truncated" } else { "incomplete" }, None, true)
            }
        };
        clock.guard()?;
        let status = if blocked {
            Status::Unresolved
        } else {
            Status::Answered
        };
        let mut text =
            format!("Task {id} · {state} · through {next} of {watermark} durable records{lines}");
        if let Some(effect) = launcher.as_ref() {
            text.push_str(&format!("\n  Unconfirmed launcher {effect}"));
        }
        if let Some(value) = outstanding.as_ref() {
            text.push_str(&format!(
                "\n  Unconfirmed {} effect {}",
                value["operation"].as_str().unwrap_or_default(),
                value["effect"].as_str().unwrap_or_default()
            ));
        }
        if next < watermark {
            text.push_str(&format!(
                "\n  More records · nymcode recover {id} --after {next}"
            ));
        }
        if blocked {
            text.push_str(
                "\n  Delivery blocked. Preserve the journal and reconcile outstanding effects.",
            );
        }
        text.push_str(
            "\n  Historical only. No restored grants, automatic retries or current verification.",
        );
        ui.report(status,&text,json!({"schema":"bolt.recovery/1","task":id,"state":state,"recorded":recorded,
            "watermark":watermark,"through":next,"more":next<watermark,"revision":revision,"events":rows,
            "pending":outstanding,"launcher":launcher,"grants_restored":0,"effects_replayed":0,"current":false}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_consistent_proper_prefixes_can_be_torn() {
        let prior = [4; 32];
        let frame = encode_frame(&json!({"event":"example"}), 8, &prior).unwrap();
        for end in 1..frame.len() {
            assert!(truncated(&frame[..end], 8, &prior));
        }
        assert!(!truncated(&frame, 8, &prior));
        assert!(!truncated(&frame[..HEADER], 7, &prior));
        assert!(!truncated(&frame[..HEADER], 8, &[8; 32]));
        let mut other = frame.clone();
        other[8..12].copy_from_slice(&u32::MAX.to_le_bytes());
        assert!(!truncated(&other, 8, &prior));
        other[0] ^= 1;
        assert!(!truncated(&other[..3], 8, &prior));
    }
}
