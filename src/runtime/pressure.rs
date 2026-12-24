//! Host diagnostics. A controller usually shares its cgroup with other
//! processes. Never attribute that cgroup's high-water mark to this task.
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct Sample {
    pub available_mib: Option<u64>,
    pub cgroup_v2: Option<Group>,
    pub macos_footprint_bytes: Option<u64>,
    pub macos_peak_footprint_bytes: Option<u64>,
    pub macos_pressure_level: Option<i32>,
    pub windows_working_set_bytes: Option<u64>,
    pub windows_peak_working_set_bytes: Option<u64>,
}
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct Group {
    pub current_bytes: Option<u64>,
    pub lifetime_peak_bytes: Option<u64>,
    pub limit_bytes: Option<u64>,
    pub high_bytes: Option<u64>,
    pub swap_bytes: Option<u64>,
    pub high_events: Option<u64>,
    pub oom_events: Option<u64>,
    pub oom_kills: Option<u64>,
    pub pressure_some_total_us: Option<u64>,
    pub pressure_full_total_us: Option<u64>,
}

#[cfg(target_os = "linux")]
mod linux {
    use super::*;
    use std::{
        fs::File,
        io::Read,
        path::{Component, Path, PathBuf},
    };

    fn bounded(path: impl AsRef<Path>) -> Option<String> {
        let mut out = String::with_capacity(128);
        File::open(path)
            .ok()?
            .take(4097)
            .read_to_string(&mut out)
            .ok()?;
        (out.len() <= 4096).then_some(out)
    }
    fn effective() -> Option<PathBuf> {
        let membership = bounded("/proc/self/cgroup")?;
        let relative = membership.lines().find_map(|s| s.strip_prefix("0::/"))?;
        if Path::new(relative)
            .components()
            .any(|c| !matches!(c, Component::Normal(_)))
        {
            return None;
        }
        Some(Path::new("/sys/fs/cgroup").join(relative))
    }
    fn number(path: &Path, field: &str) -> Option<u64> {
        bounded(path.join(field))?.trim().parse().ok()
    }
    fn event(text: &str, key: &str) -> Option<u64> {
        text.lines().find_map(|line| {
            let (k, v) = line.split_once(' ')?;
            if k == key { v.parse().ok() } else { None }
        })
    }
    fn stall(text: &str, key: &str) -> Option<u64> {
        let mut fields = text
            .lines()
            .find(|s| s.starts_with(key))?
            .split_ascii_whitespace();
        fields.find_map(|v| v.strip_prefix("total=")?.parse().ok())
    }
    pub(super) fn sample(full: bool) -> Sample {
        let mut available =
            super::super::field("/proc/meminfo", "MemAvailable:").map(|kib| kib / 1024);
        let mut sample = Sample {
            available_mib: available,
            ..Sample::default()
        };
        let Some(dir) = effective() else {
            return sample;
        };
        let diagnostic = |file: &str| if full { bounded(dir.join(file)) } else { None };
        let events = diagnostic("memory.events").unwrap_or_default();
        let pressure = diagnostic("memory.pressure").unwrap_or_default();
        let counters = Group {
            current_bytes: number(&dir, "memory.current"),
            lifetime_peak_bytes: diagnostic("memory.peak").and_then(|v| v.trim().parse().ok()),
            limit_bytes: number(&dir, "memory.max"),
            high_bytes: number(&dir, "memory.high"),
            swap_bytes: diagnostic("memory.swap.current").and_then(|v| v.trim().parse().ok()),
            high_events: event(&events, "high"),
            oom_events: event(&events, "oom"),
            oom_kills: event(&events, "oom_kill"),
            pressure_some_total_us: stall(&pressure, "some "),
            pressure_full_total_us: stall(&pressure, "full "),
        };
        if counters.current_bytes.is_none() {
            return sample;
        }
        for parent in dir
            .ancestors()
            .take_while(|p| p.starts_with("/sys/fs/cgroup"))
        {
            let (current, limit, high) = if parent == dir {
                (
                    counters.current_bytes,
                    counters.limit_bytes,
                    counters.high_bytes,
                )
            } else {
                (
                    number(parent, "memory.current"),
                    number(parent, "memory.max"),
                    number(parent, "memory.high"),
                )
            };
            for ceiling in [limit, high].into_iter().flatten() {
                available = available
                    .zip(current)
                    .map(|(a, c)| a.min(ceiling.saturating_sub(c) / 1048576));
            }
        }
        sample.available_mib = available;
        sample.cgroup_v2 = Some(counters);
        sample
    }
    #[cfg(test)]
    mod tests {
        use super::*;
        #[test]
        fn counters_are_separate_and_missing_is_unknown() {
            let events = "oom 8\noom_kill 2\nhigh 12\n";
            assert_eq!(event(events, "oom"), Some(8));
            assert_eq!(event(events, "oom_kill"), Some(2));
            assert_eq!(event(events, "max"), None);
            assert_eq!(
                stall(
                    "some avg10=0.4 total=813\nfull avg10=0.2 total=126\n",
                    "full "
                ),
                Some(126)
            );
            assert_eq!(stall("some avg10=1.0\n", "some "), None);
        }
    }
}

#[cfg(target_os = "linux")]
pub fn sample() -> Sample {
    linux::sample(true)
}

#[cfg(target_os = "linux")]
pub fn available() -> Sample {
    linux::sample(false)
}
#[cfg(not(target_os = "linux"))]
pub fn available() -> Sample {
    sample()
}

#[cfg(target_os = "macos")]
#[allow(
    deprecated,
    reason = "The pinned libc bindings expose the two required system port accessors without a second Mach ABI dependency."
)]
pub fn sample() -> Sample {
    use std::mem::{MaybeUninit, size_of};
    unsafe extern "C" {
        fn mach_port_deallocate(
            task: libc::mach_port_t,
            name: libc::mach_port_t,
        ) -> libc::kern_return_t;
    }
    let mut s = Sample::default();
    // SAFETY: Apple rusage_info_v4, sysctl and host_statistics64 each
    // receive a buffer of the requested ABI type. Only read on success.
    unsafe {
        let mut usage = MaybeUninit::<libc::rusage_info_v4>::zeroed();
        if libc::proc_pid_rusage(
            libc::getpid(),
            libc::RUSAGE_INFO_V4,
            usage.as_mut_ptr().cast(),
        ) == 0
        {
            let usage = usage.assume_init();
            s.macos_footprint_bytes = Some(usage.ri_phys_footprint);
            s.macos_peak_footprint_bytes = Some(usage.ri_lifetime_max_phys_footprint);
        }
        let mut pressure = 0i32;
        let mut n = size_of::<i32>();
        if libc::sysctlbyname(
            c"kern.memorystatus_vm_pressure_level".as_ptr(),
            (&mut pressure as *mut i32).cast(),
            &mut n,
            std::ptr::null_mut(),
            0,
        ) == 0
            && n == size_of::<i32>()
        {
            s.macos_pressure_level = Some(pressure);
        }
        let host = libc::mach_host_self();
        let mut vm = MaybeUninit::<libc::vm_statistics64>::zeroed();
        let mut count = libc::HOST_VM_INFO64_COUNT;
        let page = libc::sysconf(libc::_SC_PAGESIZE);
        if libc::host_statistics64(
            host,
            libc::HOST_VM_INFO64,
            vm.as_mut_ptr().cast(),
            &mut count,
        ) == 0
            && count == libc::HOST_VM_INFO64_COUNT
            && page > 0
        {
            let vm = vm.assume_init();
            // Free and inactive pages are a scheduling estimate. Physical
            // footprint and system pressure are reported independently.
            s.available_mib =
                Some((vm.free_count as u64 + vm.inactive_count as u64) * page as u64 / 1048576);
        }
        mach_port_deallocate(libc::mach_task_self(), host);
    }
    s
}

#[cfg(windows)]
pub fn sample() -> Sample {
    use windows_sys::Win32::System::{
        ProcessStatus::{K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS},
        SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX},
        Threading::GetCurrentProcess,
    };
    let mut s = Sample::default();
    // SAFETY: initialized size fields and full-size writable OS records.
    unsafe {
        let mut status = MEMORYSTATUSEX {
            dwLength: std::mem::size_of::<MEMORYSTATUSEX>() as u32,
            ..Default::default()
        };
        if GlobalMemoryStatusEx(&mut status) != 0 {
            s.available_mib = Some(status.ullAvailPhys / 1048576);
        }
        let mut counters = PROCESS_MEMORY_COUNTERS {
            cb: std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32,
            ..Default::default()
        };
        let bytes = counters.cb;
        if K32GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, bytes) != 0 {
            s.windows_working_set_bytes = Some(counters.WorkingSetSize as u64);
            s.windows_peak_working_set_bytes = Some(counters.PeakWorkingSetSize as u64);
        }
    }
    s
}

#[cfg(not(any(windows, target_os = "linux", target_os = "macos")))]
pub fn sample() -> Sample {
    Sample::default()
}
