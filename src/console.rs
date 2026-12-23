use std::sync::{Arc, atomic::AtomicBool};
#[cfg(windows)]
pub fn install(cancel: Arc<AtomicBool>) -> bool {
    use std::sync::{OnceLock, atomic::Ordering};
    use windows_sys::Win32::System::Console::{
        CTRL_BREAK_EVENT, CTRL_C_EVENT, SetConsoleCtrlHandler,
    };

    static FLAG: OnceLock<Arc<AtomicBool>> = OnceLock::new();
    unsafe extern "system" fn handle(signal: u32) -> i32 {
        if matches!(signal, CTRL_C_EVENT | CTRL_BREAK_EVENT)
            && let Some(flag) = FLAG.get()
        {
            flag.store(true, Ordering::SeqCst);
            return 1;
        }
        0 // Let the system handle close, logoff and shutdown.
    }

    if FLAG.set(cancel).is_err() {
        return false;
    }
    // SAFETY: The callback has the Win32 handler ABI and accesses only
    // process-lifetime atomic state initialized before registration.
    unsafe { SetConsoleCtrlHandler(Some(handle), 1) != 0 }
}

#[cfg(unix)]
pub fn install(cancel: Arc<AtomicBool>) -> bool {
    [signal_hook::consts::SIGINT, signal_hook::consts::SIGTERM]
        .into_iter()
        .all(|n| signal_hook::flag::register(n, cancel.clone()).is_ok())
}
