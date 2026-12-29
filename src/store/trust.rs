//! A local preference for ordinary interactive chat. The project supplies
//! neither the preference nor the authority to expand the provider's rights.
use super::*;
use crate::provider::{Route, bedrock, chatgpt, local};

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
    Bedrock(
        bedrock::Method,
        Box<bedrock::Plan>,
        Box<bedrock::CredentialPin>,
    ),
}

#[derive(PartialEq)]
pub(crate) struct Access {
    pub(crate) permissions: u8,
    pub(crate) project: PathBuf,
    identity: String,
    location: PathBuf,
    target: Target,
    local_profile: Option<PathBuf>,
    // Never serialized. The trust record contains only a scoped binding.
    aws: Option<Box<bedrock::Auth>>,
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
            Route::Bedrock
                if setup.allow_metered
                    && setup.bedrock_budget.is_none()
                    && limits.paid_api_limit_microusd.is_none() =>
            {
                limits.permit(Some(&project), &[crate::policy::Right::Bedrock])?;
                let plan = bedrock::Plan::new(
                    setup.region.as_deref().unwrap_or_default(),
                    setup.model.as_deref().unwrap_or_default(),
                )?;
                setup.aws.current(&project)?;
                let pin = setup
                    .aws
                    .pin("project-trust")
                    .ok_or_else(|| Problem::blocked("Reconnect with /login bedrock."))?;
                Target::Bedrock(setup.aws.method(), Box::new(plan), pin)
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
                && matches!(v[96], b'r' | b'y' | b's' | b'f')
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
            aws: matches!(setup.provider, Route::Bedrock).then(|| Box::new(setup.aws.clone())),
            selection,
            binding,
            saved,
        })
    }

    pub(crate) fn across_folders(&self) -> bool {
        matches!(self.permissions, b's' | b'f')
    }

    pub(crate) fn private_state(&self) -> &Path {
        &self.location
    }

    pub(crate) fn label(&self) -> String {
        match &self.target {
            Target::ChatGpt(profile, model, _) => {
                format!("ChatGPT ({profile}, {model}), using your plan")
            }
            Target::Bedrock(method, plan, _) => {
                let name = if let bedrock::Method::Profile(n) = method {
                    n.as_str()
                } else {
                    method.label()
                };
                format!(
                    "Bedrock ({name}, {}, {}), AWS charges apply",
                    plan.region, plan.model
                )
            }
            Target::Local(plan) if plan.reuse_prefix => "Local · caches one prefix".into(),
            Target::Local(plan) if plan.fixture() => "Offline demo".into(),
            Target::Local(_) => "Local".into(),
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
        if (self.permissions == b's') != r.sandbox.is_some()
            || (self.permissions == b'f') != r.host_commands.is_some()
        {
            return Err(Problem::blocked(
                "The task no longer matches your permission.",
            ));
        }
        let same = match &self.target {
            Target::Local(plan) => r.local.as_ref() == Some(plan),
            Target::Bedrock(_, plan, _) => {
                r.bedrock.as_ref() == Some(plan)
                    && r.bedrock_pin.is_some()
                    && self
                        .aws
                        .as_ref()
                        .is_some_and(|aws| aws.pin(&r.task) == r.bedrock_pin)
            }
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
            Some(selection) if !self.across_folders() => selection.pinned(),
            _ => None,
        };
        if !same || r.addons.as_deref() != expected || r.bedrock.is_some() != self.aws.is_some() {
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
            Target::Bedrock(method, _, pin) => {
                clock
                    .limits
                    .permit(Some(&self.project), &[crate::policy::Right::Bedrock])?;
                let aws = self.aws.as_ref().ok_or_else(damaged)?;
                aws.current(&self.project)?;
                clock.limits.paid_api_limit_microusd.is_none()
                    && aws.method() == *method
                    && aws.pin("project-trust").as_ref() == Some(pin)
            }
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
        if self.permissions == b's' {
            let (project, dir) = root(&self.project)?;
            if project != self.project || crate::source::directory_id(&dir)? != self.identity {
                return Err(Problem::stale(
                    "The project folder changed. Check /permissions.",
                ));
            }
        }
        if self.trusted() && record(&self.location, &self.project)? != self.saved {
            return Err(Problem::blocked(
                "Project trust was revoked or changed. Start a new request.",
            ));
        }
        Ok(())
    }
}

impl Receipt {
    pub(super) fn saved(
        &mut self,
        identity: String,
        timing: crate::runtime::SaveTiming,
    ) -> Result<()> {
        if !valid_hex(&identity, 64)
            || timing.elapsed_us < self.elapsed_us
            || self.install_index.is_none()
            || self.host.is_some()
        {
            return Err(damaged());
        }
        self.trace.saved(&self.task, &self.revision, timing);
        self.trace.validate(&self.task, timing.elapsed_us)?;
        self.elapsed_us = timing.elapsed_us;
        match timing.stop {
            Some(Status::Cancelled) => self.issue(Problem::new(
                Status::Cancelled,
                "Cancelled as the project save finished. Files were saved.",
            )),
            Some(Status::Exhausted) => self.issue(Problem::exhausted(
                "Deadline reached or unavailable as the project save finished. Files were saved.",
            )),
            None if !self.limits.expired(timing.elapsed_us) => (),
            _ => return Err(damaged()),
        }
        self.install_identity = Some(identity);
        self.host = Some(true);
        Ok(())
    }

    pub(super) fn installable(&self) -> bool {
        !self.patch.is_empty()
            && self.scope.inventory.project
            && self.host_commands.is_none()
            && self.sandbox.is_none()
            && !self.outstanding()
            && ((self.status == Status::Verified && self.problems.is_empty())
                || (self.status == Status::Partial
                    && self.frozen.is_none()
                    && self.problems.len() == 1))
    }
}

fn original_index(bytes: &[u8]) -> String {
    crate::problem::digest("bolt.saved-originals/1", &[bytes])
}

impl Store {
    pub(super) fn create_originals(&self, r: &mut Receipt) -> Result<Dir> {
        let name = format!("{}-original", r.task);
        let backup = create_directory(&self.dir, &name).inspect_err(|_| {
            // Creation can succeed before reopen, permission checks or the
            // directory sync fails. Treat any surviving name just as replay does.
            if !matches!(retention::exists(&self.dir, &name), Ok(false)) {
                r.host = None;
            }
        })?;
        r.host = None;
        Ok(backup)
    }

    /// A list supplied by a backup never selects a filesystem path. It must
    /// match the ordered, hashed list from the journal. Read numbered leaves
    /// one at a time and compare each body to the original sealed manifest.
    pub(super) fn validate_originals(&self, r: &Receipt, expected: &str) -> Result<()> {
        for suffix in ["install", "installed"] {
            if retention::exists(&self.dir, &format!("{}.{suffix}", r.task))? {
                return Err(damaged());
            }
        }
        let dir = self
            .dir
            .open_dir_nofollow(format!("{}-original", r.task))
            .map_err(|_| damaged())?;
        private(&dir)?;
        let list = read_checked(&dir, "paths.json", FRAME_LIMIT)?;
        if original_index(&list) != expected {
            return Err(damaged());
        }
        let paths: Vec<String> = serde_json::from_slice(&list).map_err(|_| damaged())?;
        if paths.is_empty()
            || paths.len() > r.scope.entries.len()
            || paths.windows(2).any(|p| p[0] >= p[1])
        {
            return Err(damaged());
        }
        for (i, path) in paths.iter().enumerate() {
            let e = r.scope.entries.get(path).ok_or_else(damaged)?;
            if !e.editable() || !e.manifest.present || e.manifest.bytes > nymcode_core::FILE_CAP {
                return Err(damaged());
            }
            let bytes = read_checked(&dir, &format!("{i}.before"), e.manifest.bytes)?;
            let source = std::str::from_utf8(&bytes).map_err(|_| damaged())?;
            if e.image(source) != e.manifest {
                return Err(damaged());
            }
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
        journal: Option<&mut Journal>,
        clock: &Clock,
    ) -> Result<()> {
        if self.permissions != b'y'
            || !r.installable()
            || (r.status == Status::Partial && !finished_unchecked)
        {
            return Ok(());
        }
        let journal = journal.ok_or_else(damaged)?;
        // Both frames have fixed-width identities. Reserve their full space
        // before creating backups or touching any project file.
        if LIMIT.saturating_sub(journal.written) < 1024 {
            return Err(Problem::exhausted("Journal space is low. No project save."));
        }
        let mark = r.trace.start(clock, "project_save", &r.revision);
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
        let list = serde_json::to_vec(&paths).map_err(|_| damaged())?;
        if list.len() > FRAME_LIMIT {
            return Err(Problem::exhausted(
                "The original file list exceeds the save limit.",
            ));
        }
        let backup = store.create_originals(r)?;
        for (index, path) in paths.iter().enumerate() {
            put(
                &backup,
                &format!("{index}.before"),
                original[*path].as_bytes(),
            )?;
        }
        put(&backup, "paths.json", &list)?;
        let originals = original_index(&list);
        r.scope.guard(original)?;
        check()?;
        let mut staged = std::collections::BTreeMap::new();
        journal.append(&Record::Installing {
            revision: r.revision.clone(),
            originals: originals.clone(),
        })?;
        r.install_index = Some(originals);
        journal.validate(&store, r)?;
        for path in paths {
            check()?;
            let identity =
                crate::source::install(&r.scope, path, &original[path], &files[path], check)?;
            staged.insert(path.as_str(), identity);
        }
        let (_, identity) = r.scope.observe_postimage(&r.revision, Some(&staged))?;
        let timing = mark.saved(clock);
        let cut = journal.written as u64;
        r.saved(identity.clone(), timing)?;
        if journal
            .append(&Record::Installed { identity, timing })
            .and_then(|_| journal.validate(&store, r))
            .is_err()
        {
            // A failed sync may leave the whole final frame readable. Keep
            // the durable intent, never announce or infer successful delivery.
            r.host = None;
            r.install_identity = None;
            return Err(journal.withdraw(cut));
        }
        Ok(())
    }
}
