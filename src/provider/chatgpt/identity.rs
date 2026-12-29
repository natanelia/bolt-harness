//! ID tokens prove identity. Only the granted scopes authorize plan usage.
use super::wire::{Client, Endpoint, ISSUER, RESOURCE};
use crate::{
    problem::{Problem, Result, digest},
    provider::provider_error,
    runtime::{Clock, wall_ms},
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD as B64};
use ring::signature::{RSA_PKCS1_2048_8192_SHA256, RsaPublicKeyComponents};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use zeroize::{Zeroize, Zeroizing};

pub(super) const SCOPES: &str =
    "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct";
pub(super) const NEW: &str = "dynamic_agent_client";
pub(super) fn now() -> u64 {
    wall_ms() / 1000
}
pub(super) fn form(pairs: &[(&str, &str)]) -> Zeroizing<String> {
    Zeroizing::new(
        form_urlencoded::Serializer::new(String::new())
            .extend_pairs(pairs.iter().copied())
            .finish(),
    )
}
pub(super) fn id(s: &str) -> bool {
    (1..=255).contains(&s.len())
        && s != NEW
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}
pub(super) fn random<const N: usize>() -> Result<[u8; N]> {
    let mut b = [0; N];
    getrandom::fill(&mut b)
        .map_err(|_| Problem::blocked("No secure random source for ChatGPT sign-in."))?;
    Ok(b)
}

fn invalid() -> Problem {
    provider_error(
        "OpenAI identity or token response could not be verified. No account was changed.",
    )
}

#[derive(Deserialize)]
struct Header {
    alg: String,
    kid: String,
    #[serde(default)]
    crit: Vec<String>,
}
#[derive(Deserialize)]
struct Claims {
    iss: String,
    aud: Value,
    sub: String,
    exp: u64,
    iat: u64,
    nbf: Option<u64>,
    nonce: Option<String>,
    azp: Option<String>,
}
#[derive(Deserialize)]
struct Jwks {
    keys: Vec<Key>,
}
#[derive(Deserialize)]
struct Key {
    kty: String,
    kid: Option<String>,
    alg: Option<String>,
    #[serde(rename = "use")]
    usage: Option<String>,
    n: Option<String>,
    e: Option<String>,
}

fn decode(s: &str) -> Result<Vec<u8>> {
    B64.decode(s).map_err(|_| invalid())
}

fn verify(
    token: &str,
    keys: &[u8],
    client: &str,
    nonce: Option<&str>,
    time: u64,
) -> Result<String> {
    let (signing, signature) = token.rsplit_once('.').ok_or_else(invalid)?;
    let (header, claims) = signing.split_once('.').ok_or_else(invalid)?;
    let h: Header = serde_json::from_slice(&decode(header)?).map_err(|_| invalid())?;
    if h.alg != "RS256" || h.kid.is_empty() || h.kid.len() > 255 || !h.crit.is_empty() {
        return Err(invalid());
    }
    let jwks: Jwks = serde_json::from_slice(keys).map_err(|_| invalid())?;
    let mut matching = jwks
        .keys
        .into_iter()
        .filter(|k| k.kid.as_deref() == Some(&h.kid));
    let k = matching.next().ok_or_else(invalid)?;
    if matching.next().is_some()
        || k.kty != "RSA"
        || k.alg.is_some_and(|alg| alg != "RS256")
        || k.usage.is_some_and(|u| u != "sig")
    {
        return Err(invalid());
    }
    let public = RsaPublicKeyComponents {
        n: decode(&k.n.ok_or_else(invalid)?)?,
        e: decode(&k.e.ok_or_else(invalid)?)?,
    };
    public
        .verify(
            &RSA_PKCS1_2048_8192_SHA256,
            signing.as_bytes(),
            &decode(signature)?,
        )
        .map_err(|_| invalid())?;
    let c: Claims = serde_json::from_slice(&decode(claims)?).map_err(|_| invalid())?;
    let audience = c.aud == client
        || c.aud
            .as_array()
            .is_some_and(|a| a.len() == 1 && a[0] == client);
    if !audience
        || !id(client)
        || c.iss != ISSUER
        || c.sub.is_empty()
        || c.sub.len() > 512
        || c.exp <= time
        || c.exp <= c.iat
        || c.iat > time.saturating_add(60)
        || c.nbf.is_some_and(|t| t > time.saturating_add(60))
        || c.azp.is_some_and(|v| v != client)
        || nonce.is_some_and(|n| c.nonce.as_deref() != Some(n))
    {
        return Err(invalid());
    }
    Ok(digest(
        "bolt.chatgpt.identity/1",
        &[ISSUER.as_bytes(), client.as_bytes(), c.sub.as_bytes()],
    ))
}

#[derive(Deserialize, Serialize)]
pub(super) struct Grant {
    pub access_token: String,
    #[serde(default)]
    pub refresh_token: Option<String>,
    #[serde(default)]
    id_token: Option<String>,
    token_type: String,
    pub expires_in: u64,
    pub scope: String,
    #[serde(default)]
    pub earliest_refresh_at: Option<Value>,
}

impl Drop for Grant {
    fn drop(&mut self) {
        self.access_token.zeroize();
        self.refresh_token.zeroize();
        self.id_token.zeroize();
    }
}

impl Grant {
    fn has(&self, scope: &str) -> bool {
        self.scope.split_ascii_whitespace().any(|s| s == scope)
    }
    pub fn permits(&self) -> bool {
        self.has("chatgpt.tokens.use.direct") && self.has("resource.invoke")
    }
    pub fn validate(&self) -> Result<()> {
        let token_ok =
            |s: &str| !s.is_empty() && s.len() <= 32768 && s.bytes().all(|b| b.is_ascii_graphic());
        if !self.token_type.eq_ignore_ascii_case("Bearer")
            || !token_ok(&self.access_token)
            || self.refresh_token.as_ref().is_some_and(|t| !token_ok(t))
            || self.id_token.as_ref().is_some_and(|t| !token_ok(t))
            || !(1..=86400).contains(&self.expires_in)
            || self.scope.len() > 2048
            || !self.has("openid")
            || self.has("offline_access") != self.refresh_token.is_some()
        {
            return Err(invalid());
        }
        Ok(())
    }
    pub fn identity(
        &self,
        http: &Client,
        clock: &Clock,
        client: &str,
        nonce: Option<&str>,
    ) -> Result<String> {
        let token = self.id_token.as_deref().ok_or_else(invalid)?;
        let (status, keys) =
            http.small(clock, Endpoint::Keys, Zeroizing::new(String::new()), None)?;
        if status != 200 {
            return Err(invalid());
        }
        verify(token, &keys, client, nonce, now())
    }
    pub fn validate_refresh(
        &mut self,
        http: &Client,
        clock: &Clock,
        client: &str,
        expected: &str,
        prior: &Grant,
    ) -> Result<()> {
        if self.refresh_token.is_none() || self.refresh_token == prior.refresh_token {
            return Err(invalid());
        }
        if self.id_token.is_some() {
            if self.identity(http, clock, client, None)? != expected {
                return Err(invalid());
            }
        } else {
            self.id_token = prior.id_token.clone();
        }
        self.validate()
    }
}

#[derive(Clone, Copy)]
pub(super) enum Failure {
    Invalid,
    Unavailable,
    Unknown,
}
pub(super) struct Rejection {
    pub problem: Problem,
    pub kind: Failure,
}
impl From<Problem> for Rejection {
    fn from(problem: Problem) -> Self {
        Self {
            problem,
            kind: Failure::Unknown,
        }
    }
}
pub(super) fn exchange(
    http: &Client,
    clock: &Clock,
    body: Zeroizing<String>,
) -> std::result::Result<Grant, Rejection> {
    let (status, bytes) = http.small(clock, Endpoint::Exchange, body, None)?;
    if status != 200 {
        let error: Value = serde_json::from_slice(&bytes).unwrap_or_default();
        let code = error["error"]
            .as_str()
            .or_else(|| error["error"]["code"].as_str());
        let (kind, message) = match code {
            Some(
                "invalid_grant"
                | "invalid_refresh_token"
                | "token_expired"
                | "refresh_token_expired"
                | "refresh_token_invalidated"
                | "refresh_token_reused",
            ) => (
                Failure::Invalid,
                "The ChatGPT authorization is no longer valid. Sign in again with nymcode login.",
            ),
            Some("invalid_client") => (
                Failure::Unavailable,
                "OpenAI did not recognize this NymCode registration. Check your ChatGPT settings.",
            ),
            _ if status == 429 || status >= 500 => (
                Failure::Unavailable,
                "ChatGPT token renewal is temporarily unavailable. Try again later.",
            ),
            _ => (
                Failure::Unknown,
                "OpenAI did not confirm the token exchange. No automatic retry.",
            ),
        };
        return Err(Rejection {
            kind,
            problem: provider_error(message),
        });
    }
    let grant: Grant = serde_json::from_slice(&bytes).map_err(|_| invalid())?;
    grant.validate()?;
    Ok(grant)
}

pub(super) fn refresh_form(client: &str, secret: &str) -> Zeroizing<String> {
    form(&[
        ("grant_type", "refresh_token"),
        ("client_id", client),
        ("refresh_token", secret),
        ("resource", RESOURCE),
    ])
}

// Authorization failures can also mean temporary infrastructure or a
// workspace restriction. Retire a session only on an explicit token error.
pub(super) fn disconnected(status: u16, bytes: &[u8]) -> bool {
    if status != 401 {
        return false;
    }
    let Ok(error) = crate::wire::parse::<Value>(bytes) else {
        return false;
    };
    matches!(
        error["error"]["code"]
            .as_str()
            .or_else(|| error["error"].as_str()),
        Some("invalid_token" | "token_revoked" | "token_invalidated" | "refresh_token_invalidated")
    )
}
