use super::provider_error;
use crate::{problem::Result, runtime::Clock};
use std::{
    io::{self, Read},
    sync::mpsc,
    thread,
    time::Duration,
};

/// Time the first positive body read below all buffering and frame parsing.
/// This is when the HTTP library delivers bytes, independent of headers.
pub(super) struct Body<'a, R> {
    pub stream: R,
    pub clock: &'a Clock,
    pub start: u64,
    pub first: &'a mut Option<u64>,
}
impl<R: Read> Read for Body<'_, R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let n = self.stream.read(buf)?;
        if n > 0 && self.first.is_none() {
            *self.first = Some(self.clock.elapsed().saturating_sub(self.start));
        }
        Ok(n)
    }
}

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
        .user_agent(concat!("NymCode/", env!("CARGO_PKG_VERSION")))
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
    wait_with_notice(clock, seconds, |_| {}, move |c, _| work(c))
}

/// A worker may signal the first validated response fragment once. Only
/// the task owner may render events. Leave a reserved slot for the reply
/// even when the consumer of the progress notification is disconnected.
pub(super) fn wait_with_notice<T: Send + 'static>(
    clock: &Clock,
    seconds: u64,
    notice: impl FnOnce(u64),
    work: impl FnOnce(&Clock, &mut dyn FnMut(u64)) -> Result<T> + Send + 'static,
) -> Result<T> {
    enum Message<T> {
        Started(u64),
        Complete(Result<T>),
    }
    let mut notice = Some(notice);
    let deadline = crate::runtime::Deadline::after(Duration::from_secs(seconds));
    let check = move |clock: &Clock| {
        clock.guard()?;
        if deadline.expired() {
            return Err(provider_error("The HTTPS request timed out."));
        }
        Ok(())
    };
    check(clock)?;
    let (tx, rx) = mpsc::sync_channel(2);
    let copy = clock.clone();
    thread::Builder::new()
        .name("nymcode-https".into())
        .spawn(move || {
            let mut sent = false;
            let mut signal = |us| {
                if !std::mem::replace(&mut sent, true) {
                    let _ = tx.try_send(Message::Started(us));
                }
            };
            let result = check(&copy).and_then(|_| work(&copy, &mut signal));
            let _ = tx.send(Message::Complete(result));
        })
        .map_err(|_| provider_error("Cannot start an HTTPS worker."))?;
    loop {
        check(clock)?;
        match rx.recv_timeout(Duration::from_millis(25)) {
            Ok(Message::Started(us)) => {
                check(clock)?;
                if let Some(callback) = notice.take() {
                    callback(us);
                }
            }
            Ok(Message::Complete(v)) => {
                check(clock)?;
                return v;
            }
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(_) => return Err(provider_error("The HTTPS worker stopped unexpectedly.")),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{problem::Status, runtime::Limits};
    use std::sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    };

    #[test]
    fn a_notice_never_blocks_the_final_reply_or_transfers_partial_content() {
        let stop = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(60, 128), stop);
        let mut observed = Vec::new();
        let (done, confirmation) = mpsc::channel();
        let reply = wait_with_notice(
            &clock,
            5,
            |us| {
                observed.push(us);
                done.send(()).unwrap();
            },
            move |_, notify| {
                notify(17);
                notify(18);
                confirmation.recv_timeout(Duration::from_secs(2)).unwrap();
                Ok(42)
            },
        )
        .unwrap();
        assert_eq!((observed, reply), (vec![17], 42));
        let result = wait_with_notice(&clock, 5, |_| panic!("unexpected notice"), |_, _| Ok(19));
        assert_eq!(result.unwrap(), 19);
    }

    #[test]
    fn elapsed_operations_do_not_start_and_cancellation_blocks_late_replies() {
        let stop = Arc::new(AtomicBool::new(false));
        let clock = Clock::new(Limits::new(60, 128), stop.clone());
        let expired = wait::<()>(&clock, 0, |_| {
            panic!("expired operation reached the worker")
        });
        assert!(expired.unwrap_err().reason.contains("timed out"));
        let result = wait(&clock, 5, move |_| {
            stop.store(true, Ordering::SeqCst);
            Ok("late")
        });
        assert_eq!(result.unwrap_err().status, Status::Cancelled);
    }
}
