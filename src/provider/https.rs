use super::provider_error;
use crate::{problem::Result, runtime::Clock};
use std::{sync::mpsc, thread, time::Duration};

#[inline(never)]
pub(super) fn agent(secure: bool) -> ureq::Agent {
    // The cross-platform build uses ring for TLS and OIDC verification.
    // This provider does not advertise hybrid post-quantum key exchange.
    #[allow(deprecated)]
    let _ = rustls::crypto::ring::default_provider().install_default();
    let config = ureq::Agent::config_builder()
        .proxy(None)
        .https_only(secure)
        .http_status_as_error(false)
        .max_redirects(0)
        .max_response_header_size(32 * 1024)
        .max_idle_connections(2)
        .max_idle_connections_per_host(1)
        .user_agent(concat!("Bolt/", env!("CARGO_PKG_VERSION")))
        .timeout_connect(Some(Duration::from_secs(10)))
        .timeout_global(Some(Duration::from_secs(150)))
        .timeout_per_read(Some(Duration::from_secs(60)))
        .build();
    ureq::Agent::new_with_config(config)
}
pub(super) fn wait<T: Send + 'static>(
    clock: &Clock,
    seconds: u64,
    work: impl FnOnce(&Clock) -> Result<T> + Send + 'static,
) -> Result<T> {
    clock.guard()?;
    let (tx, rx) = mpsc::sync_channel(1);
    let started = clock.elapsed();
    let copy = clock.clone();
    thread::Builder::new()
        .name("bolt-https".into())
        .spawn(move || {
            let result = copy.guard().and_then(|_| work(&copy));
            let _ = tx.send(result);
        })
        .map_err(|_| provider_error("Cannot start an HTTPS worker."))?;
    loop {
        clock.guard()?;
        if clock.elapsed().saturating_sub(started) >= seconds * 1_000_000 {
            return Err(provider_error("The HTTPS request timed out."));
        }
        match rx.recv_timeout(Duration::from_millis(25)) {
            Ok(v) => return v,
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(_) => return Err(provider_error("The HTTPS worker stopped unexpectedly.")),
        }
    }
}
