//! A separate private directory holds encrypted accounts. No repository,
//! task journal or --state directory controls the active sign-in.
pub(crate) mod bedrock;
use super::{
    identity::{Grant, id, now, random},
    key::{Key, Source},
};
use crate::{
    problem::{Problem, Result, valid_hex},
    provider::{outside_project, provider_error},
    runtime::Clock,
    source,
    store::{self, Store},
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD as B64};
use cap_fs_ext::{FollowSymlinks, OpenOptionsFollowExt};
use cap_std::fs::{Dir, OpenOptions};
use ring::{aead, hmac};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::{
    env,
    io::{ErrorKind, Write},
    path::{Path, PathBuf},
    time::Duration,
};
use zeroize::Zeroizing;

const MAX: usize = 192 * 1024;

fn damaged() -> Problem {
    Problem::blocked("Cannot verify the protected NymCode account. No credentials were sent.")
}
fn vault_io() -> Problem {
    Problem::blocked("Cannot read or persist the private NymCode credential vault.")
}

pub(super) fn check_name(name: &str) -> Result<()> {
    if !(1..=32).contains(&name.len())
        || !name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
    {
        return Err(Problem::blocked(
            "Choose a NymCode account name of 1 to 32 lowercase letters, digits or hyphens.",
        ));
    }
    Ok(())
}

fn location() -> Result<PathBuf> {
    #[cfg(windows)]
    let base = env::var_os("LOCALAPPDATA").map(PathBuf::from);
    #[cfg(not(windows))]
    let base = env::home_dir();
    Ok(base
        .filter(|p| p.is_absolute())
        .ok_or_else(vault_io)?
        .join(".nymcode-auth"))
}

fn read<T: DeserializeOwned>(dir: &Dir, name: &str) -> Result<Option<T>> {
    match dir.symlink_metadata(name) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err(vault_io()),
        Ok(meta) => {
            #[cfg(unix)]
            {
                use cap_std::fs::MetadataExt;
                // SAFETY: geteuid takes no arguments.
                if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o077 != 0 {
                    return Err(damaged());
                }
            }
            if !meta.is_file() {
                return Err(damaged());
            }
        }
    }
    let bytes = source::read_checked(dir, name, MAX)?;
    serde_json::from_slice(&bytes)
        .map(Some)
        .map_err(|_| damaged())
}

fn write<T: Serialize>(dir: &Dir, name: &str, value: &T) -> Result<()> {
    let bytes = serde_json::to_vec(value).map_err(|_| vault_io())?;
    if bytes.len() > MAX {
        return Err(vault_io());
    }
    let temp = format!("stage-{}.tmp", store::id()?);
    let mut file = store::create_file(dir, &temp, false)?;
    let result = (|| {
        file.write_all(&bytes)
            .and_then(|_| file.sync_all())
            .map_err(|_| vault_io())?;
        drop(file);
        dir.rename(&temp, dir, name).map_err(|_| vault_io())?;
        store::sync_dir(dir)
    })();
    if result.is_err() {
        let _ = dir.remove_file(&temp);
    }
    result
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Host {
    pub id: String,
    pub source: Source,
    check: String,
}
impl Host {
    fn create(clock: &Clock, portable: bool) -> Result<(Self, Key)> {
        let mut uuid = random::<16>()?;
        uuid[6] = uuid[6] & 0x0f | 0x40;
        uuid[8] = uuid[8] & 0x3f | 0x80;
        let s = hex::encode(uuid);
        let id = format!(
            "urn:uuid:{}-{}-{}-{}-{}",
            &s[..8],
            &s[8..12],
            &s[12..16],
            &s[16..20],
            &s[20..]
        );
        let (source, key) = Source::create(clock, &id, portable)?;
        let check = hex::encode(hmac::sign(
            &hmac::Key::new(hmac::HMAC_SHA256, &key[..]),
            id.as_bytes(),
        ));
        Ok((Self { id, source, check }, key))
    }
    pub fn unlock(&self, clock: &Clock) -> Result<Key> {
        let key = self.source.unlock(clock, &self.id)?;
        let expected = hex::decode(&self.check).map_err(|_| damaged())?;
        hmac::verify(
            &hmac::Key::new(hmac::HMAC_SHA256, &key[..]),
            self.id.as_bytes(),
            &expected,
        )
        .map_err(|_| {
            Problem::blocked(
                "Could not unlock the NymCode vault. Check the selected profile or local passphrase.",
            )
        })?;
        Ok(key)
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Profile {
    pub client: String,
    pub identity: String,
    pub session: Option<Session>,
    // Mark pending before refresh or logout. A crash cannot revive an old
    // refresh token or permit an implicit replay of an uncertain exchange.
    pub uncertain: bool,
    pub welcomed: bool,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Session {
    pub id: String,
    pub expires: u64,
    pub plan: bool,
    pub renewable: bool,
    nonce: String,
    sealed: String,
}

impl Profile {
    pub fn new(client: String, identity: String) -> Self {
        Self {
            client,
            identity,
            session: None,
            uncertain: false,
            welcomed: false,
        }
    }
    pub fn active(&self) -> Result<&Session> {
        if self.uncertain {
            return Err(provider_error(
                "A previous credential change was not confirmed. Sign in again with nymcode login.",
            ));
        }
        self.session.as_ref().ok_or_else(signed_out)
    }
    pub fn allowed(&self) -> Result<&Session> {
        let current = self.active()?;
        if !current.plan {
            return Err(provider_error(
                "ChatGPT plan access is disabled. Run nymcode login --enable-plan to request consent.",
            ));
        }
        if !current.renewable && current.expires <= now() {
            return Err(signed_out());
        }
        Ok(current)
    }
    fn aad(&self, account: &str, host: &str, s: &Session) -> Result<Vec<u8>> {
        serde_json::to_vec(&(
            "bolt.chatgpt/1",
            host,
            account,
            &self.client,
            &self.identity,
            &s.id,
            s.expires,
            s.plan,
            s.renewable,
        ))
        .map_err(|_| damaged())
    }
    pub fn seal(
        &mut self,
        account: &str,
        host: &str,
        key: &Key,
        grant: &Grant,
        session: String,
        issued: u64,
    ) -> Result<()> {
        grant.validate()?;
        let nonce = random::<12>()?;
        let mut s = Session {
            id: session,
            expires: issued.checked_add(grant.expires_in).ok_or_else(damaged)?,
            plan: grant.permits(),
            renewable: grant.refresh_token.is_some(),
            nonce: B64.encode(nonce),
            sealed: String::new(),
        };
        let aad = self.aad(account, host, &s)?;
        let mut data = Zeroizing::new(serde_json::to_vec(grant).map_err(|_| damaged())?);
        cipher(key)?
            .seal_in_place_append_tag(
                aead::Nonce::assume_unique_for_key(nonce),
                aead::Aad::from(aad),
                &mut *data,
            )
            .map_err(|_| damaged())?;
        s.sealed = B64.encode(&data[..]);
        self.session = Some(s);
        self.uncertain = false;
        Ok(())
    }
    pub fn open(&self, account: &str, host: &str, key: &Key) -> Result<Grant> {
        let s = self.active()?;
        let mut data = Zeroizing::new(B64.decode(&s.sealed).map_err(|_| damaged())?);
        let nonce = B64.decode(&s.nonce).map_err(|_| damaged())?;
        let bytes = cipher(key)?
            .open_in_place(
                aead::Nonce::try_assume_unique_for_key(&nonce).map_err(|_| damaged())?,
                aead::Aad::from(self.aad(account, host, s)?),
                &mut data,
            )
            .map_err(|_| damaged())?;
        let grant: Grant = serde_json::from_slice(bytes).map_err(|_| damaged())?;
        grant.validate()?;
        if grant.permits() != s.plan || grant.refresh_token.is_some() != s.renewable {
            return Err(damaged());
        }
        Ok(grant)
    }
}

fn cipher(key: &Key) -> Result<aead::LessSafeKey> {
    aead::UnboundKey::new(&aead::CHACHA20_POLY1305, &key[..])
        .map(aead::LessSafeKey::new)
        .map_err(|_| damaged())
}

pub(super) fn signed_out() -> Problem {
    provider_error(
        "Signed out of NymCode. Run nymcode login in a terminal to continue with ChatGPT.",
    )
}

pub(super) struct Vault {
    dir: Dir,
    filename: String,
}
pub(super) struct Locked<'a> {
    vault: &'a Vault,
    _lock: std::fs::File,
}

impl Vault {
    pub fn locate(name: &str, project: Option<&Path>, create: bool) -> Result<Option<Self>> {
        check_name(name)?;
        let path = location()?;
        outside_project(project, &path)?;
        if !create && !path.try_exists().map_err(|_| vault_io())? {
            return Ok(None);
        }
        let dir = Store::open(Some(&path), project, create)?.into_dir();
        Ok(Some(Self {
            dir,
            filename: format!("profile-{name}.json"),
        }))
    }
    pub fn host(&self) -> Result<Option<Host>> {
        let host: Option<Host> = read(&self.dir, "host.json")?;
        if let Some(h) = &host
            && (!h.id.starts_with("urn:uuid:")
                || h.id.len() != 45
                || !h.id[9..]
                    .bytes()
                    .all(|b| b.is_ascii_hexdigit() || b == b'-')
                || !valid_hex(&h.check, 64))
        {
            return Err(damaged());
        }
        Ok(host)
    }
    pub fn profile(&self) -> Result<Option<Profile>> {
        let p: Option<Profile> = read(&self.dir, &self.filename)?;
        if let Some(p) = &p
            && (!id(&p.client)
                || !valid_hex(&p.identity, 64)
                || p.session.as_ref().is_some_and(|s| !valid_hex(&s.id, 32)))
        {
            return Err(damaged());
        }
        Ok(p)
    }
    pub fn lock(&self, clock: &Clock) -> Result<Locked<'_>> {
        let file = self.lock_file(&format!("{}.lock", self.filename), clock)?;
        Ok(Locked {
            vault: self,
            _lock: file,
        })
    }
    fn lock_file(&self, name: &str, clock: &Clock) -> Result<std::fs::File> {
        let mut opts = OpenOptions::new();
        opts.read(true)
            .write(true)
            .create(true)
            .follow(FollowSymlinks::No);
        #[cfg(unix)]
        {
            use cap_std::fs::OpenOptionsExt;
            opts.mode(0o600)
                .custom_flags(libc::O_NONBLOCK | libc::O_NOCTTY);
        }
        let lock = self
            .dir
            .open_with(name, &opts)
            .map_err(|_| vault_io())?
            .into_std();
        let meta = lock.metadata().map_err(|_| vault_io())?;
        if !meta.is_file() {
            return Err(damaged());
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            // SAFETY: geteuid has no arguments.
            if meta.uid() != unsafe { libc::geteuid() }
                || meta.nlink() != 1
                || meta.mode() & 0o077 != 0
            {
                return Err(damaged());
            }
        }
        let start = clock.elapsed();
        loop {
            clock.guard()?;
            match lock.try_lock() {
                Ok(()) => {
                    return Ok(lock);
                }
                Err(std::fs::TryLockError::WouldBlock) if clock.elapsed() - start < 30_000_000 => {
                    std::thread::sleep(Duration::from_millis(25))
                }
                Err(_) => {
                    return Err(Problem::blocked(
                        "The NymCode account is busy or cannot be locked.",
                    ));
                }
            }
        }
    }
}

impl Locked<'_> {
    pub fn host_key(&self, clock: &Clock, portable: bool) -> Result<(Host, Key)> {
        // Accounts serialize independently. Only first use can initialize
        // the shared host key. Recheck the file under the creation lock.
        let _init = if self.vault.host()?.is_none() {
            Some(self.vault.lock_file("host.lock", clock)?)
        } else {
            None
        };
        if let Some(host) = self.vault.host()? {
            if portable && !matches!(host.source, Source::Passphrase) {
                return Err(Problem::blocked(
                    "This vault already uses the operating system's credential store.",
                ));
            }
            let key = host.unlock(clock)?;
            return Ok((host, key));
        }
        if self.vault.profile()?.is_some() {
            return Err(damaged());
        }
        let (host, key) = Host::create(clock, portable)?;
        write(&self.vault.dir, "host.json", &host)?;
        Ok((host, key))
    }
    pub fn save(&self, p: &Profile) -> Result<()> {
        write(&self.vault.dir, &self.vault.filename, p)
    }
    pub fn disconnected(&self) -> Result<Problem> {
        let mut profile = self.vault.profile()?.ok_or_else(signed_out)?;
        self.retire(&mut profile, false)?;
        Ok(provider_error(
            "ChatGPT no longer accepts this session. Run nymcode login to sign in again.",
        ))
    }
    pub fn retire(&self, p: &mut Profile, uncertain: bool) -> Result<()> {
        p.session = None;
        p.uncertain = uncertain;
        self.save(p)
    }
}
