//! Historical patches never revive a handle, grant, test result or dispatch.
//! The full journal must validate through Delivery before exposing any row.
use super::*;

#[derive(Serialize)]
pub struct Revision {
    pub index: u32,
    pub revision: String,
    pub bytes: usize,
    pub check_digest: Option<String>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub host_rejection: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub stopped_after: Option<u8>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub tested_files: Vec<u8>,
}

/// The position of a failed file can differ from its original contract
/// number. Reconstruct the actual execution prefix only after the whole
/// journal has proved the launch order, group size and completion.
fn file_order(members: usize, first: Option<u8>, stopped: Option<u8>) -> Result<Vec<u8>> {
    let mut order = contract::test_order(members, first).ok_or_else(damaged)?;
    if let Some(stop) = stopped.map(usize::from) {
        if !(1..members).contains(&stop) {
            return Err(damaged());
        }
        order.truncate(stop);
    }
    Ok(order.into_iter().map(|i| (i + 1) as u8).collect())
}

pub struct History {
    pub receipt: Receipt,
    pub rows: Vec<Revision>,
    pub patch: Option<String>,
    selected: Option<usize>,
}

impl History {
    pub fn chosen(&self) -> Result<&Revision> {
        self.selected.and_then(|i| self.rows.get(i)).ok_or_else(|| {
            Problem::blocked("Choose an existing private patch from nymcode revisions.")
        })
    }
}

impl Store {
    pub fn history(&self, task: &str, at: Option<&str>) -> Result<History> {
        let mut rows = Vec::new();
        let mut patch = None;
        let mut selected = None;
        let (receipt, _) = self
            .read_records(task, |record| match record {
                Record::Revision {
                    revision,
                    patch: body,
                } => {
                    // Every row requires a journal frame, so the byte quota
                    // bounds the count well below u32::MAX.
                    let index = rows.len() as u32 + 1;
                    if at.is_none_or(|v| v == revision || v == format!("r{index}")) {
                        selected = Some(rows.len());
                        if at.is_some() {
                            patch = Some(body.clone());
                        }
                    }
                    rows.push(Revision {
                        index,
                        revision: revision.clone(),
                        bytes: body.len(),
                        check_digest: None,
                        host_rejection: false,
                        stopped_after: None,
                        tested_files: Vec::new(),
                    });
                }
                Record::Check {
                    revision,
                    evidence,
                    host_rejection,
                    stopped_after,
                    ..
                } => {
                    if let Some(row) = rows.last_mut()
                        && *revision == row.revision
                    {
                        row.check_digest = Some(evidence.clone());
                        row.host_rejection = *host_rejection;
                        row.stopped_after = *stopped_after;
                    }
                }
                _ => {}
            })?
            .complete()?;
        receipt.authority()?;
        if let Some(frozen) = &receipt.frozen
            && frozen.plan.members() > 1
        {
            for row in &mut rows {
                if row.check_digest.is_some() {
                    row.tested_files = file_order(
                        frozen.plan.members(),
                        receipt.first_test(&row.revision),
                        row.stopped_after,
                    )?;
                }
            }
        }
        if at.is_some() && selected.is_none() {
            return Err(Problem::blocked(
                "No matching revision in this task. Use a full ID or rN.",
            ));
        }
        Ok(History {
            receipt,
            rows,
            patch,
            selected,
        })
    }

    pub fn continuation(
        &self,
        id: &str,
        child: &Receipt,
        fork: bool,
        at: Option<&str>,
        aws: &crate::provider::bedrock::Auth,
    ) -> Result<(Parent, String)> {
        let mut history = self.history(id, at)?;
        let parent = &history.receipt;
        if parent.outstanding() || parent.status == Status::Unresolved {
            return Err(Problem::recovery(
                "Resolve the previous task before continuing.",
            ));
        }
        if !matches!(parent.intent.as_str(), "fix" | "run" | "chat")
            || parent.provider != child.provider
            || parent.bedrock != child.bedrock
            || parent.local != child.local
            // Cache writes are a current-chat preference. Continue only on
            // the same route and registration, without inheriting an opt-in.
            || parent.chatgpt.as_ref().map(|p| (&p.profile, &p.model))
                != child.chatgpt.as_ref().map(|p| (&p.profile, &p.model))
            || !(matches!(
                parent.status,
                Status::Failed | Status::Partial | Status::Exhausted | Status::Cancelled
            ) || fork && parent.status == Status::Verified)
            || parent.problems.iter().any(|p| {
                !matches!(
                    p.status,
                    Status::Failed | Status::Partial | Status::Exhausted | Status::Cancelled
                )
            })
        {
            return Err(Problem::blocked(
                "Select an eligible coding task with the same provider, profile and model. Use --fork for a new goal on a verified patch.",
            ));
        }
        if parent.chatgpt.is_some()
            && !parent
                .registration
                .as_ref()
                .zip(child.registration.as_ref())
                .is_some_and(|(a, b)| a.same_owner(b))
        {
            return Err(Problem::blocked(
                "The saved patch belongs to a different or unavailable ChatGPT registration. Restore the original account or start a new task.",
            ));
        }
        if parent.bedrock.is_some() {
            aws.continuation(parent, child)?;
        }
        if parent.explain_change && !child.explain_change && !fork {
            return Err(Problem::blocked(
                "Keep --explain-change on this continuation or explicitly fork a new goal.",
            ));
        }
        if parent.scope != child.scope {
            return Err(Problem::stale(
                "Reconfirm the unchanged project, selected paths and permissions to continue.",
            ));
        }
        let extension = if parent.frozen.is_some() && parent.frozen != child.frozen {
            if !fork {
                return Err(Problem::blocked(
                    "Keep the original checks and their exact inputs when continuing a task. Use --fork for additional cases.",
                ));
            }
            Some(regrade::Prefix::for_fork(parent, child, history.chosen()?)?)
        } else {
            None
        };
        if let Some(note) = self.feedback(parent)?
            && note["action"] != "revise"
        {
            return Err(Problem::blocked(
                "A completed accept or reject decision closes this proposal.",
            ));
        }
        parent.current()?;
        let row = history.chosen()?;
        let origin = Parent {
            task: parent.task.clone(),
            revision: row.revision.clone(),
            status: parent.status,
            elapsed_us: parent.elapsed_us,
            decisions: parent.usage.decisions,
            branch: fork.then_some(row.index),
            prior_check: row.check_digest.clone(),
            regrade: None,
            extension,
        };
        let patch = history.patch.take().unwrap_or(history.receipt.patch);
        Ok((origin, patch))
    }
}

#[cfg(test)]
mod file_order_tests {
    use super::file_order;

    #[test]
    fn historical_file_numbers_follow_actual_execution() {
        for n in 2..=4 {
            for member in 1..=n {
                let first = (member != 1).then_some(member as u8);
                let mut expected = (1..=n as u8).collect::<Vec<_>>();
                expected.remove(member - 1);
                expected.insert(0, member as u8);
                assert_eq!(file_order(n, first, None).unwrap(), expected);
                for stop in 1..n {
                    let prefix = file_order(n, first, Some(stop as u8)).unwrap();
                    assert_eq!(prefix, expected[..stop]);
                    assert_eq!(prefix.last(), Some(&expected[stop - 1]));
                }
                for invalid in [0, n as u8, 5] {
                    assert!(file_order(n, first, Some(invalid)).is_err());
                }
            }
        }
        assert!(file_order(3, Some(4), Some(1)).is_err());
    }
}
