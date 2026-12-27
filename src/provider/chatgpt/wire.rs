//! The complete list of destinations. The project, process environment,
//! model, redirects and OpenID discovery cannot add a host or change a path.
pub(super) use crate::provider::https::wait;
use crate::{
    problem::{Problem, Result},
    provider::provider_error,
    runtime::Clock,
};
use std::io::Read;
use zeroize::Zeroizing;

pub(super) const ISSUER: &str = "https://auth.openai.com";
pub(super) const RESOURCE: &str = "https://api.openai.com/v1";
pub(super) const AUTHORIZE: &str = "https://auth.openai.com/api/accounts/authorize";
pub(super) const USAGE: &str = "https://chatgpt.com/settings/usage";

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Endpoint {
    Keys,
    Exchange,
    Revoke,
    Models,
    Responses,
}

impl Endpoint {
    fn url(self) -> &'static str {
        match self {
            Self::Keys => "https://auth.openai.com/.well-known/jwks.json",
            Self::Exchange => "https://auth.openai.com/api/accounts/oauth/token",
            Self::Revoke => "https://auth.openai.com/api/accounts/oauth/revoke",
            Self::Models => "https://api.openai.com/v1/models",
            Self::Responses => "https://api.openai.com/v1/responses",
        }
    }
}

#[cfg(test)]
pub(super) static FIXTURE_PORT: std::sync::OnceLock<u16> = std::sync::OnceLock::new();

#[derive(Clone)]
pub(super) struct Client(ureq::Agent);

pub(super) struct Reply {
    pub status: u16,
    pub stream: bool,
    pub body: ureq::Body,
    pub reported: Option<super::status::Reported>,
}

impl Reply {
    pub fn data(self, cap: usize) -> Result<Zeroizing<Vec<u8>>> {
        let mut out = Zeroizing::new(Vec::with_capacity(4096));
        self.body
            .into_reader()
            .take(cap as u64 + 1)
            .read_to_end(&mut out)
            .map_err(|_| provider_error("The OpenAI response was interrupted."))?;
        if out.len() > cap {
            return Err(provider_error(
                "The OpenAI response exceeded its size limit.",
            ));
        }
        Ok(out)
    }
}

impl Client {
    pub fn new() -> Self {
        #[cfg(test)]
        let secure = FIXTURE_PORT.get().is_none();
        #[cfg(not(test))]
        let secure = true;
        Self(crate::provider::https::agent(secure))
    }

    pub fn request(
        &self,
        endpoint: Endpoint,
        data: &str,
        bearer: Option<&str>,
        collect_status: bool,
    ) -> Result<Reply> {
        use Endpoint::*;
        let url = endpoint.url();
        #[cfg(test)]
        let url = {
            let port = FIXTURE_PORT
                .get()
                .expect("Tests may only use the isolated loopback service");
            let path = url
                .strip_prefix(ISSUER)
                .or_else(|| url.strip_prefix("https://api.openai.com"))
                .unwrap();
            format!("http://127.0.0.1:{port}{path}")
        };
        // A bearer is never sent to the identity issuer. Token and revocation
        // requests never go to the model endpoint.
        let response = match (endpoint, bearer) {
            (Keys, None) => self.0.get(url).call(),
            (Exchange | Revoke, None) => self
                .0
                .post(url)
                .header("Content-Type", "application/x-www-form-urlencoded")
                .send(data),
            (Models, Some(key)) => self
                .0
                .get(url)
                .header("Authorization", format!("Bearer {key}"))
                .call(),
            (Responses, Some(key)) => self
                .0
                .post(url)
                .header("Authorization", format!("Bearer {key}"))
                .header("Content-Type", "application/json")
                .header("Accept", "text/event-stream")
                .send(data),
            _ => return Err(Problem::blocked("Invalid authentication destination.")),
        }
        .map_err(|_| provider_error("OpenAI connection unavailable. No automatic retry."))?;
        let stream = response
            .headers()
            .get("content-type")
            .and_then(|v| v.to_str().ok())
            .and_then(|s| s.split(';').next())
            .is_some_and(|v| v.trim().eq_ignore_ascii_case("text/event-stream"));
        let status = response.status().as_u16();
        if response
            .headers()
            .get("content-encoding")
            .is_some_and(|v| v != "identity")
        {
            return Err(provider_error("Unexpected content encoding from OpenAI."));
        }
        Ok(Reply {
            status,
            stream,
            reported: (collect_status && endpoint == Responses && status == 200 && stream).then(
                || super::status::Reported::capture(response.headers(), crate::runtime::wall_ms()),
            ),
            body: response.into_body(),
        })
    }

    /// A worker owns one bounded exchange. It cannot start a follow-up
    /// request, update credentials or dispatch tools.
    pub fn small(
        &self,
        clock: &Clock,
        endpoint: Endpoint,
        form: Zeroizing<String>,
        bearer: Option<Zeroizing<String>>,
    ) -> Result<(u16, Zeroizing<Vec<u8>>)> {
        let client = self.clone();
        wait(clock, 25, move |_| {
            let response = client.request(
                endpoint,
                &form,
                bearer.as_deref().map(String::as_str),
                false,
            )?;
            let status = response.status;
            let limit = if endpoint == Endpoint::Models {
                2 * 1024 * 1024
            } else {
                128 * 1024
            };
            Ok((status, response.data(limit)?))
        })
    }
}
