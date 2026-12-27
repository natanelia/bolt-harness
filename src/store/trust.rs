//! A local preference for ordinary interactive chat. The project supplies
//! neither the preference nor the authority to expand the provider's rights.
use super::*;
use crate::provider::{Route, chatgpt, local};

const MAX: usize = 128;

fn location(state: Option<&Path>, project: &Path) -> Result<PathBuf> {
    let path = match state {
        Some(p) => destination(p)?,
        None => destination(&default_root()?)?,
    };
    if path.starts_with(project) {
        return Err(Problem::blocked(
            "Project trust must be stored outside the project.",
        ));
    }
    Ok(path)
}

fn name(project: &Path) -> String {
    format!("trust-{}.v1", hash_json("bolt.project.path/1", &project))
}

fn record(location: &Path, project: &Path) -> Result<Option<Vec<u8>>> {
    if !location
        .try_exists()
        .map_err(|e| Problem::io("Cannot inspect trust settings", e))?
    {
        return Ok(None);
    }
    let store = Store::open(Some(location), Some(project), false)?;
    retention::bytes(&store.dir, &name(project), MAX)
}

pub(crate) fn revoke(state: Option<&Path>, base: &Path) -> Result<bool> {
    let (project, _) = root(base)?;
    let location = location(state, &project)?;
    let Some(data) = record(&location, &project)? else {
        return Ok(false);
    };
    let store = Store::open(Some(&location), Some(&project), false)?;
    retention::remove(&store.dir, &name(&project), &data, MAX)?;
    Ok(true)
}

#[derive(Serialize, PartialEq, Eq)]
enum Target {
    ChatGpt(String, String, chatgpt::Registration),
    Local(local::Plan),
}

#[derive(PartialEq)]
pub(crate) struct Access {
    pub(crate) permissions: u8,
    pub(crate) project: PathBuf,
    identity: String,
    location: PathBuf,
    target: Target,
    local_profile: Option<PathBuf>,
    selection: Option<Box<crate::addons::Options>>,
    binding: String,
    saved: Option<Vec<u8>>,
}

impl Access {
    pub(crate) fn inspect(
        setup: &crate::Setup,
        state: Option<&Path>,
        clock: &Clock,
    ) -> Result<Self> {
        let (project, dir) = root(&setup.scope.base)?;
        let identity = crate::source::directory_id(&dir)?;
        let location = location(state, &project)?;
        let limits = &clock.limits;
        let target = match setup.provider {
            Route::ChatGpt => {
                let profile = limits.account(setup.account.as_deref())?;
                let model = setup.model.as_deref().unwrap_or(chatgpt::DEFAULT_MODEL);
                let registration = chatgpt::Registration::inspect_for_chat(
                    Some(profile),
                    Some(model),
                    &project,
                    "project-trust",
                    clock,
                )?;
                Target::ChatGpt(profile.into(), model.into(), registration)
            }
            Route::Local => {
                limits.permit(Some(&project), &[crate::policy::Right::Local])?;
                let profile = setup
                    .local_profile
                    .as_deref()
                    .ok_or_else(|| Problem::blocked("Select a local model profile."))?;
                Target::Local(local::Plan::inspect(profile, &project)?)
            }
            _ => return Err(Problem::blocked("This route needs per-request review.")),
        };
        // Version the exact scope. Never derive the grant from a checkout
        // marker. A different root object, destination or policy must ask.
        let mut binding = hash_json(
            "bolt.chat.project/2",
            &(&project, &identity, &target, &limits.policy_id),
        );
        // A tool that can contact a separate process keeps its independent
        // approval. Pure local selections bind both content and order.
        if setup.addons.uses_mcp() {
            return Err(Problem::blocked("MCP needs a separate request review."));
        }
        let selection = if let Some(loaded) = setup.addons.load(&project, limits)? {
            if setup.addons.pinned() != Some(&loaded.plan) {
                return Err(Problem::blocked("Review the selected add-ons first."));
            }
            binding = hash_json("bolt.chat.selection/1", &(&binding, &loaded.plan));
            Some(Box::new(setup.addons.clone()))
        } else {
            None
        };
        let saved = record(&location, &project)?.filter(|v| {
            v.len() == 97
                && matches!(v[96], b'r' | b'y' | b'f')
                && v.starts_with(binding.as_bytes())
                && v[64..96].iter().all(u8::is_ascii_hexdigit)
        });
        Ok(Self {
            permissions: saved.as_ref().map_or(0, |v| v[96]),
            project,
            identity,
            location,
            target,
            local_profile: setup.local_profile.clone(),
            selection,
            binding,
            saved,
        })
    }

    pub(crate) fn label(&self) -> String {
        match &self.target {
            Target::ChatGpt(profile, model, _) => {
                format!("ChatGPT ({profile}, {model}), using your plan")
            }
            Target::Local(plan) if plan.reuse_prefix => {
                "the selected local model (retains one prompt prefix for reuse)".into()
            }
            Target::Local(plan) if plan.fixture() => "the offline demo model".into(),
            Target::Local(_) => "the selected local model".into(),
        }
    }

    pub(crate) fn token(&self) -> Option<&[u8]> {
        self.saved.as_deref()
    }
    pub(crate) fn trusted(&self) -> bool {
        self.saved.is_some()
    }

    pub(crate) fn save(&mut self) -> Result<()> {
        let store = Store::open(Some(&self.location), Some(&self.project), true)?;
        let dir = &store.dir;
        let key = name(&self.project);
        if retention::exists(dir, &key)? {
            crate::source::checked_leaf(dir, &key, MAX)?;
        }
        // A revocation followed by a fresh grant cannot revive a pending turn.
        let data = format!("{}{}{}", self.binding, id()?, self.permissions as char).into_bytes();
        let tmp = format!("trust-{}.tmp", id()?);
        put(dir, &tmp, &data)?;
        if let Err(e) = dir.rename(&tmp, dir, &key) {
            let _ = dir.remove_file(&tmp);
            return Err(Problem::io("Cannot save project trust", e));
        }
        sync_dir(dir)?;
        self.saved = Some(data);
        Ok(())
    }

    pub(crate) fn root(&self) -> (&Path, &str) {
        (&self.project, &self.identity)
    }

    pub(crate) fn check_root(&self, scope: &Scope) -> Result<()> {
        if self.project != scope.root || self.identity != scope.root_id {
            return Err(Problem::stale(
                "The project folder changed. Check the folder and try again.",
            ));
        }
        Ok(())
    }

    pub(crate) fn check_task(&self, r: &Receipt, clock: &Clock) -> Result<()> {
        self.check_root(&r.scope)?;
        let same = match &self.target {
            Target::Local(plan) => r.local.as_ref() == Some(plan),
            Target::ChatGpt(profile, model, owner) => {
                r.chatgpt
                    .as_ref()
                    .is_some_and(|p| p.profile == *profile && p.model == *model)
                    && r.registration
                        .as_ref()
                        .is_some_and(|actual| owner.same_owner(actual))
            }
        };
        let expected = match &self.selection {
            Some(selection) if self.permissions != b'f' => selection.pinned(),
            _ => None,
        };
        if !same || r.addons.as_deref() != expected || r.bedrock.is_some() {
            return Err(Problem::blocked(
                "The model or tools changed. Review the project again.",
            ));
        }
        self.current(clock)
    }

    /// The saved grant and the local account record can change independently.
    /// A pending reply cannot authorize work after either one changes.
    pub(crate) fn current(&self, clock: &Clock) -> Result<()> {
        if let Some(selection) = &self.selection {
            // Publication can run after the last model wait. Reopen advice
            // here too, and reject any change to the approved selection.
            selection.load(&self.project, &clock.limits)?;
        }
        let matches = match &self.target {
            Target::Local(plan) => match &self.local_profile {
                Some(path) => *plan == local::Plan::inspect(path, &self.project)?,
                None => false,
            },
            Target::ChatGpt(profile, model, owner) => {
                *owner
                    == chatgpt::Registration::inspect_for_chat(
                        Some(profile),
                        Some(model),
                        &self.project,
                        "project-trust",
                        clock,
                    )?
            }
        };
        if !matches {
            return Err(Problem::blocked(
                "The model or account changed. Review project access again.",
            ));
        }
        self.guard()
    }

    pub(crate) fn guard(&self) -> Result<()> {
        if self.trusted() && record(&self.location, &self.project)? != self.saved {
            return Err(Problem::blocked(
                "Project trust was revoked or changed. Start a new request.",
            ));
        }
        Ok(())
    }
}

impl Access {
    /// The private task has already been committed. Installation is a separate
    /// effect. Preserve all preimages and record intent before the first swap.
    pub(crate) fn publish(
        &self,
        r: &mut Receipt,
        original: &Original,
        files: &Files,
        finished_unchecked: bool,
        clock: &Clock,
    ) -> Result<()> {
        let complete = r.status == Status::Verified && r.problems.is_empty();
        let unchecked = r.status == Status::Partial
            && r.frozen.is_none()
            && finished_unchecked
            && r.problems.len() == 1;
        if self.permissions != b'y'
            || r.patch.is_empty()
            || !(complete || unchecked)
            || r.outstanding()
        {
            return Ok(());
        }
        self.check_task(r, clock)?;
        r.current_with(Some(original))?;
        if r.scope.private_id(files, original)? != r.revision {
            return Err(Problem::stale("Candidate changed."));
        }
        let check = || {
            clock.guard()?;
            self.current(clock)?;
            clock.limits.permit(
                Some(&self.project),
                &[crate::policy::Right::Edit, crate::policy::Right::Publish],
            )
        };
        check()?;
        let store = Store::open(Some(&self.location), Some(&self.project), false)?;
        let paths: Vec<_> = original
            .keys()
            .filter(|p| files.get(*p) != original.get(*p))
            .collect();
        if paths.is_empty() {
            return Err(Problem::stale("Empty candidate."));
        }
        for path in &paths {
            crate::source::can_install(&r.scope, path)?;
        }
        let backup = create_directory(&store.dir, &format!("{}-original", r.task))?;
        for (index, path) in paths.iter().enumerate() {
            put(
                &backup,
                &format!("{index}.before"),
                original[*path].as_bytes(),
            )?;
        }
        put(
            &backup,
            "paths.json",
            &serde_json::to_vec(&paths).map_err(|_| damaged())?,
        )?;
        r.scope.guard(original)?;
        check()?;
        let mut staged = std::collections::BTreeMap::new();
        // Even an error from put can leave a readable but unsynced intent.
        r.host = None;
        put(
            &store.dir,
            &format!("{}.install", r.task),
            r.revision.as_bytes(),
        )?;
        for path in paths {
            check()?;
            let identity =
                crate::source::install(&r.scope, path, &original[path], &files[path], check)?;
            staged.insert(path.as_str(), identity);
        }
        let (_, identity) = r.scope.observe_postimage(&r.revision, Some(&staged))?;
        put(
            &store.dir,
            &format!("{}.installed", r.task),
            format!("v2:{}:{identity}", r.revision).as_bytes(),
        )?;
        r.install_identity = Some(identity);
        r.host = Some(true);
        Ok(())
    }
}
