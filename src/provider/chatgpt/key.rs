//! OS storage holds a random vault key only. On a machine without a
//! desktop credential store an interactive passphrase can unlock the vault.
use super::identity::random;
use crate::{
    problem::{Problem, Result},
    runtime::Clock,
};
use serde::{Deserialize, Serialize};
use std::io::{self, IsTerminal};
use zeroize::Zeroizing;
pub(super) type Key = Zeroizing<[u8; 32]>;

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Source {
    Passphrase,
    #[cfg(target_os = "linux")]
    SecretService,
    #[cfg(target_os = "macos")]
    Keychain,
    #[cfg(windows)]
    Dpapi(String),
}

fn unavailable() -> Problem {
    Problem::blocked(
        "The operating system could not unlock NymCode's credential vault. Check your desktop credential service.",
    )
}

impl Source {
    pub fn label(&self) -> &'static str {
        match self {
            Self::Passphrase => "passphrase",
            #[cfg(target_os = "linux")]
            Self::SecretService => "secret_service",
            #[cfg(target_os = "macos")]
            Self::Keychain => "keychain",
            #[cfg(windows)]
            Self::Dpapi(_) => "dpapi",
        }
    }
    pub fn create(clock: &Clock, host: &str, portable: bool) -> Result<(Self, Key)> {
        clock.guard()?;
        if !portable {
            let key = Zeroizing::new(random::<32>()?);
            #[cfg(target_os = "linux")]
            if std::path::Path::new("/usr/bin/secret-tool").is_file()
                && (std::env::var_os("DBUS_SESSION_BUS_ADDRESS").is_some()
                    || std::env::var_os("XDG_RUNTIME_DIR").is_some())
            {
                secret_service(clock, host, Some(&key))?;
                return Ok((Self::SecretService, key));
            }
            #[cfg(target_os = "macos")]
            {
                keychain(host, Some(&key))?;
                return Ok((Self::Keychain, key));
            }
            #[cfg(windows)]
            {
                let wrapped = dpapi(&key[..], true)?;
                return Ok((Self::Dpapi(hex::encode(&wrapped[..])), key));
            }
            #[cfg(not(any(target_os = "macos", windows)))]
            eprintln!(
                "No desktop credential service detected. NymCode will protect this vault with a local passphrase."
            );
        }
        Ok((Self::Passphrase, prompt(clock, host, true)?))
    }
    pub fn unlock(&self, clock: &Clock, host: &str) -> Result<Key> {
        clock.guard()?;
        match self {
            Self::Passphrase => prompt(clock, host, false),
            #[cfg(target_os = "linux")]
            Self::SecretService => secret_service(clock, host, None),
            #[cfg(target_os = "macos")]
            Self::Keychain => keychain(host, None),
            #[cfg(windows)]
            Self::Dpapi(wrapped) => {
                let bytes = hex::decode(wrapped).map_err(|_| unavailable())?;
                let clear = dpapi(&bytes, false)?;
                Ok(Zeroizing::new(
                    clear.as_slice().try_into().map_err(|_| unavailable())?,
                ))
            }
        }
    }
}

fn bad_input() -> Problem {
    Problem::blocked("Could not read the local vault passphrase.")
}

// Read from the controlling terminal only. Disable echo before displaying
// the prompt and bound both the wait and the allocation for a long paste.
#[cfg(unix)]
fn hidden(clock: &Clock, message: &str) -> Result<Zeroizing<String>> {
    use std::{
        fs::OpenOptions,
        io::{Read, Write},
        os::unix::{fs::OpenOptionsExt, io::AsRawFd},
    };
    let mut tty = OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(libc::O_NOCTTY | libc::O_NONBLOCK)
        .open("/dev/tty")
        .map_err(|_| bad_input())?;
    let fd = tty.as_raw_fd();
    struct Restore(i32, libc::termios);
    impl Drop for Restore {
        fn drop(&mut self) {
            // SAFETY: the terminal file outlives this guard. Restore the
            // exact mode obtained from it and discard unused prompt input.
            unsafe {
                libc::tcsetattr(self.0, libc::TCSAFLUSH, &self.1);
            }
        }
    }
    let mut initial = std::mem::MaybeUninit::uninit();
    // SAFETY: tcgetattr initializes termios only on a successful return.
    if unsafe { libc::tcgetattr(fd, initial.as_mut_ptr()) } != 0 {
        return Err(bad_input());
    }
    // SAFETY: tcgetattr succeeded above.
    let original = unsafe { initial.assume_init() };
    let mut mode = original;
    mode.c_lflag = (mode.c_lflag | libc::ICANON | libc::ISIG) & !(libc::ECHO | libc::ECHONL);
    // SAFETY: the adjusted attributes belong to the same open descriptor.
    if unsafe { libc::tcsetattr(fd, libc::TCSAFLUSH, &mode) } != 0 {
        return Err(bad_input());
    }
    let _restore = Restore(fd, original);
    tty.write_all(message.as_bytes()).map_err(|_| bad_input())?;
    let mut poll = libc::pollfd {
        fd,
        events: libc::POLLIN,
        revents: 0,
    };
    let mut buf = Zeroizing::new([0u8; 1026]);
    loop {
        clock.guard()?;
        // SAFETY: one valid pollfd, with lifetime bounded by the open file.
        let n = unsafe { libc::poll(&mut poll, 1, 40) };
        if n == 0 || (n < 0 && io::Error::last_os_error().kind() == io::ErrorKind::Interrupted) {
            continue;
        }
        if n < 0 || poll.revents & libc::POLLIN == 0 {
            return Err(bad_input());
        }
        match tty.read(&mut *buf) {
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                ) =>
            {
                continue;
            }
            Ok(n) if n > 0 && buf[n - 1] == b'\n' => {
                let _ = tty.write_all(b"\n");
                let s = std::str::from_utf8(&buf[..n - 1]).map_err(|_| bad_input())?;
                return Ok(Zeroizing::new(s.to_owned()));
            }
            _ => return Err(bad_input()),
        }
    }
}

#[cfg(windows)]
fn hidden(clock: &Clock, message: &str) -> Result<Zeroizing<String>> {
    clock.guard()?;
    let result = rpassword::prompt_password(message)
        .map(Zeroizing::new)
        .map_err(|_| bad_input());
    clock.guard()?;
    result
}

fn prompt(clock: &Clock, host: &str, create: bool) -> Result<Key> {
    let _lease = crate::chat::terminal::INPUT
        .lock()
        .map_err(|_| bad_input())?;
    if !io::stdin().is_terminal() || !io::stderr().is_terminal() {
        return Err(Problem::blocked(
            "Unlock this NymCode profile from an interactive terminal. No passphrase is read from files, flags or the environment.",
        ));
    }
    let read = |message: &str| hidden(clock, message);
    let phrase = read(if create {
        "Create a local NymCode passphrase (12+ characters, not your ChatGPT password): "
    } else {
        "Unlock the local NymCode vault: "
    })?;
    if phrase.chars().count() < 12
        || phrase.len() > 1024
        || phrase.chars().any(char::is_control)
        || (create && phrase != read("Repeat the local passphrase: ")?)
    {
        return Err(Problem::blocked(
            "Use a matching local passphrase of at least 12 characters and up to 1024 UTF-8 bytes.",
        ));
    }
    let mut key = Zeroizing::new([0u8; 32]);
    ring::pbkdf2::derive(
        ring::pbkdf2::PBKDF2_HMAC_SHA256,
        std::num::NonZeroU32::new(600_000).unwrap(),
        host.as_bytes(),
        phrase.as_bytes(),
        &mut *key,
    );
    clock.guard()?;
    Ok(key)
}

#[cfg(target_os = "linux")]
fn secret_service(clock: &Clock, host: &str, create: Option<&Key>) -> Result<Key> {
    use std::{
        io::{Read, Write},
        process::{Command, Stdio},
        time::Duration,
    };
    let mut cmd = Command::new("/usr/bin/secret-tool");
    cmd.env_clear()
        .current_dir("/")
        .env("PATH", "/usr/bin:/bin");
    for key in [
        "HOME",
        "DBUS_SESSION_BUS_ADDRESS",
        "XDG_RUNTIME_DIR",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
    ] {
        if let Some(v) = std::env::var_os(key) {
            cmd.env(key, v);
        }
    }
    if create.is_some() {
        cmd.args(["store", "--label=NymCode ChatGPT credentials"]);
    } else {
        cmd.arg("lookup");
    }
    cmd.args(["application", "nymcode", "host", host])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    crate::guest::restrict_handles(&mut cmd);
    let mut child = cmd.spawn().map_err(|_| unavailable())?;
    let result = (|| {
        let mut input = child.stdin.take().ok_or_else(unavailable)?;
        if let Some(key) = create {
            let text = Zeroizing::new(hex::encode(**key));
            input
                .write_all(text.as_bytes())
                .map_err(|_| unavailable())?;
        }
        drop(input);
        let expiry = crate::runtime::Deadline::after(Duration::from_secs(45));
        while !expiry.expired() {
            clock.guard()?;
            match child.try_wait().map_err(|_| unavailable())? {
                Some(status) if status.success() => {
                    if let Some(key) = create {
                        return Ok(key.clone());
                    }
                    let mut value = Zeroizing::new(String::new());
                    child
                        .stdout
                        .take()
                        .ok_or_else(unavailable)?
                        .take(80)
                        .read_to_string(&mut value)
                        .map_err(|_| unavailable())?;
                    let mut out = Zeroizing::new([0; 32]);
                    hex::decode_to_slice(value.trim(), &mut *out).map_err(|_| unavailable())?;
                    return Ok(out);
                }
                Some(_) => return Err(unavailable()),
                None => std::thread::sleep(Duration::from_millis(25)),
            }
        }
        Err(unavailable())
    })();
    if result.is_err() {
        let _ = child.kill();
        let _ = child.wait();
    }
    result
}

#[cfg(windows)]
fn dpapi(input: &[u8], protect: bool) -> Result<Zeroizing<Vec<u8>>> {
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::{Foundation::LocalFree, Security::Cryptography::*};
    let src = CRYPT_INTEGER_BLOB {
        cbData: u32::try_from(input.len()).map_err(|_| unavailable())?,
        pbData: input.as_ptr().cast_mut(),
    };
    let mut dest = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: null_mut(),
    };
    // SAFETY: DPAPI reads the live source buffer and allocates its output.
    // We bind to the current Windows user, copy the result and release it once.
    unsafe {
        let ok = if protect {
            CryptProtectData(
                &src,
                null(),
                null(),
                null(),
                null(),
                CRYPTPROTECT_UI_FORBIDDEN,
                &mut dest,
            )
        } else {
            CryptUnprotectData(
                &src,
                null_mut(),
                null(),
                null(),
                null(),
                CRYPTPROTECT_UI_FORBIDDEN,
                &mut dest,
            )
        };
        if ok == 0 || dest.pbData.is_null() {
            return Err(unavailable());
        }
        let bytes = std::slice::from_raw_parts_mut(dest.pbData, dest.cbData as usize);
        let copy = Zeroizing::new(bytes.to_vec());
        zeroize::Zeroize::zeroize(bytes);
        LocalFree(dest.pbData.cast());
        Ok(copy)
    }
}

#[cfg(target_os = "macos")]
fn keychain(host: &str, create: Option<&Key>) -> Result<Key> {
    use std::{
        ffi::c_void,
        ptr::{null, null_mut},
    };
    #[link(name = "Security", kind = "framework")]
    unsafe extern "C" {
        fn SecKeychainAddGenericPassword(
            keychain: *const c_void,
            sl: u32,
            s: *const u8,
            al: u32,
            a: *const u8,
            n: u32,
            data: *const c_void,
            item: *mut *mut c_void,
        ) -> i32;
        fn SecKeychainFindGenericPassword(
            keychain: *const c_void,
            sl: u32,
            s: *const u8,
            al: u32,
            a: *const u8,
            n: *mut u32,
            data: *mut *mut c_void,
            item: *mut *mut c_void,
        ) -> i32;
        fn SecKeychainItemFreeContent(list: *const c_void, data: *mut c_void) -> i32;
    }
    let service = b"nymcode.chatgpt";
    let (sl, al) = (service.len() as u32, host.len() as u32);
    // SAFETY: Security receives byte pointers with the exact lengths above.
    // Its allocation is copied only after checking its length and freed once.
    unsafe {
        if let Some(key) = create {
            let rc = SecKeychainAddGenericPassword(
                null(),
                sl,
                service.as_ptr(),
                al,
                host.as_ptr(),
                32,
                key.as_ptr().cast(),
                null_mut(),
            );
            return if rc == 0 {
                Ok(key.clone())
            } else {
                Err(unavailable())
            };
        }
        let (mut len, mut ptr) = (0u32, null_mut());
        if SecKeychainFindGenericPassword(
            null(),
            sl,
            service.as_ptr(),
            al,
            host.as_ptr(),
            &mut len,
            &mut ptr,
            null_mut(),
        ) != 0
            || ptr.is_null()
        {
            return Err(unavailable());
        }
        let mut key = Zeroizing::new([0; 32]);
        if len == 32 {
            key.copy_from_slice(std::slice::from_raw_parts(ptr.cast::<u8>(), 32));
        }
        SecKeychainItemFreeContent(null(), ptr);
        if len == 32 {
            Ok(key)
        } else {
            Err(unavailable())
        }
    }
}
