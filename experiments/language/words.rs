// The driver copies the word classifier directly from the current source.
// Keep the wrapper and markers outside the measurement.
type Result<T> = std::result::Result<T, i32>;

fn credential_error() -> i32 {
    2
}

fn display_error() -> i32 {
    1
}

include!("classifier.rs");

/// # Safety
/// The experiment driver must supply a valid non-null pointer to len
/// initialized, immutable ASCII bytes for the entire duration of the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn words(ptr: *const u8, len: usize) -> i32 {
    // SAFETY: the driver checks these preconditions outside each timed group.
    let s = unsafe { std::str::from_utf8_unchecked(std::slice::from_raw_parts(ptr, len)) };
    Screen::default().words::<true>(s).err().unwrap_or(0)
}
