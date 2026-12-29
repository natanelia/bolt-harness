//! Bedrock uses the same local protected storage and key service as ChatGPT.
//! Separate record, file lock and authenticated data domain. A named AWS
//! profile stores only the choice and never a copy of the AWS credentials.
use super::*;
use crate::provider::bedrock::{Method, Plan, profiles};

const FILE: &str = "bedrock.json";

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Saved {
    version: u8,
    pub id: String,
    pub method: Method,
    pub region: String,
    pub model: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    sealed: Option<String>,
}

fn changed() -> Problem {
    Problem::blocked("Your saved Bedrock sign-in changed. Check /login bedrock again.")
}

impl Saved {
    fn checked(vault: &Vault) -> Result<Option<Self>> {
        let saved = read::<Self>(&vault.dir, FILE)?;
        if let Some(s) = &saved {
            if s.version != 1
                || !valid_hex(&s.id, 32)
                || matches!(&s.method,Method::Profile(name) if !profiles::valid_name(name))
                || (s.method == Method::Pasted) != s.sealed.is_some()
            {
                return Err(damaged());
            }
            Plan::new(&s.region, &s.model)?;
        }
        Ok(saved)
    }

    pub fn read(project: &Path) -> Result<Option<Self>> {
        match Vault::locate("bedrock", Some(project), false)? {
            Some(v) => Self::checked(&v),
            None => Ok(None),
        }
    }

    fn aad(&self, host: &str) -> Result<Vec<u8>> {
        serde_json::to_vec(&(
            "bolt.bedrock.key/1",
            host,
            &self.id,
            &self.method,
            &self.region,
            &self.model,
        ))
        .map_err(|_| damaged())
    }

    fn seal(&mut self, host: &str, key: &Key, secret: &str) -> Result<()> {
        let nonce = random::<12>()?;
        let mut bytes = Zeroizing::new(Vec::with_capacity(
            secret.len() + aead::CHACHA20_POLY1305.tag_len(),
        ));
        bytes.extend_from_slice(secret.as_bytes());
        cipher(key)?
            .seal_in_place_append_tag(
                aead::Nonce::assume_unique_for_key(nonce),
                aead::Aad::from(self.aad(host)?),
                &mut *bytes,
            )
            .map_err(|_| damaged())?;
        self.sealed = Some(format!("{}.{}", B64.encode(nonce), B64.encode(&*bytes)));
        Ok(())
    }

    fn open(&self, host: &str, key: &Key) -> Result<Zeroizing<String>> {
        let (nonce, body) = self
            .sealed
            .as_deref()
            .and_then(|s| s.split_once('.'))
            .ok_or_else(damaged)?;
        let nonce = B64.decode(nonce).map_err(|_| damaged())?;
        let mut body = Zeroizing::new(B64.decode(body).map_err(|_| damaged())?);
        let bytes = cipher(key)?
            .open_in_place(
                aead::Nonce::try_assume_unique_for_key(&nonce).map_err(|_| damaged())?,
                aead::Aad::from(self.aad(host)?),
                &mut body,
            )
            .map_err(|_| damaged())?;
        let text = std::str::from_utf8(bytes).map_err(|_| damaged())?;
        Ok(Zeroizing::new(text.to_owned()))
    }

    pub fn unlock(&self, project: &Path, clock: &Clock) -> Result<Zeroizing<String>> {
        let vault = Vault::locate("bedrock", Some(project), false)?.ok_or_else(changed)?;
        let _lock = vault.lock_file("bedrock.lock", clock)?;
        self.match_record(&vault)?;
        let host = vault.host()?.ok_or_else(damaged)?;
        self.open(&host.id, &host.unlock(clock)?)
    }

    fn match_record(&self, vault: &Vault) -> Result<()> {
        if Self::checked(vault)?
            .as_ref()
            .is_none_or(|s| s.id != self.id)
        {
            return Err(changed());
        }
        Ok(())
    }

    pub fn forget(&self, project: &Path, clock: &Clock) -> Result<()> {
        let vault = Vault::locate("bedrock", Some(project), false)?.ok_or_else(changed)?;
        let _lock = vault.lock_file("bedrock.lock", clock)?;
        self.match_record(&vault)?;
        vault.dir.remove_file(FILE).map_err(|_| vault_io())?;
        store::sync_dir(&vault.dir)
    }

    pub fn save(
        project: &Path,
        clock: &Clock,
        previous: Option<&Self>,
        method: Method,
        plan: &Plan,
        secret: Option<&str>,
    ) -> Result<String> {
        use crate::policy::Right;
        clock.guard()?;
        clock
            .limits
            .permit(Some(project), &[Right::Bedrock, Right::Retain])?;
        if (method == Method::Pasted) != secret.is_some() {
            return Err(damaged());
        }
        let vault = Vault::locate("bedrock", Some(project), true)?.ok_or_else(vault_io)?;
        let lock = Locked {
            vault: &vault,
            _lock: vault.lock_file("bedrock.lock", clock)?,
        };
        if Self::checked(&vault)?.as_ref().map(|r| &r.id) != previous.map(|r| &r.id) {
            return Err(changed());
        }
        let mut saved = Self {
            version: 1,
            id: store::id()?,
            method,
            region: plan.region.clone(),
            model: plan.model.clone(),
            sealed: None,
        };
        if let Some(key) = secret {
            let (host, master) = lock.host_key(clock, false)?;
            saved.seal(&host.id, &master, key)?;
        }
        clock.guard()?;
        clock
            .limits
            .permit(Some(project), &[Right::Bedrock, Right::Retain])?;
        write(&vault.dir, FILE, &saved)?;
        Ok(saved.id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn key_is_protected_and_cannot_be_relabelled() {
        let mut saved = Saved {
            version: 1,
            id: "a".repeat(32),
            method: Method::Pasted,
            region: "us-east-1".into(),
            model: "demo".into(),
            sealed: None,
        };
        let key = Zeroizing::new([7; 32]);
        let token = "bedrock-token-test-only";
        saved.seal("host", &key, token).unwrap();
        assert!(!serde_json::to_string(&saved).unwrap().contains(token));
        assert_eq!(saved.open("host", &key).unwrap().as_str(), token);
        assert!(saved.open("other", &key).is_err());
        saved.region = "us-east-2".into();
        assert!(saved.open("host", &key).is_err());
    }
}
