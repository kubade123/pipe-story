//! Windows platform layer: foreground window, process name, UWP resolution,
//! idle time, lock detection, suspend/resume notifications, the stop event and
//! the single-instance mutex. Only this module talks to the Windows API.

use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use windows::core::{w, PCWSTR, PWSTR};
use windows::Win32::Foundation::{CloseHandle, GetLastError, BOOL, ERROR_ALREADY_EXISTS, HANDLE, HWND, LPARAM, WAIT_OBJECT_0};
use windows::Win32::System::Console::{
    AllocConsole, AttachConsole, GetStdHandle, SetConsoleCtrlHandler, ATTACH_PARENT_PROCESS, STD_OUTPUT_HANDLE,
};
use windows::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
};
use windows::Win32::System::Power::{PowerRegisterSuspendResumeNotification, DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS};
use windows::Win32::System::StationsAndDesktops::{
    CloseDesktop, GetUserObjectInformationW, OpenInputDesktop, DESKTOP_ACCESS_FLAGS, DESKTOP_CONTROL_FLAGS, UOI_NAME,
};
use windows::Win32::System::SystemInformation::GetTickCount;
use windows::Win32::System::Threading::{
    CreateEventW, CreateMutexW, OpenEventW, OpenMutexW, OpenProcess, QueryFullProcessImageNameW, ResetEvent, SetEvent, WaitForSingleObject,
    EVENT_MODIFY_STATE, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION, SYNCHRONIZATION_SYNCHRONIZE,
};
use windows::Win32::UI::Input::KeyboardAndMouse::{GetLastInputInfo, LASTINPUTINFO};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumChildWindows, GetForegroundWindow, GetWindowTextLengthW, GetWindowTextW, GetWindowThreadProcessId, DEVICE_NOTIFY_CALLBACK,
    PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND, PBT_APMSUSPEND,
};

use crate::segment::Sample;

const STOP_EVENT: PCWSTR = w!("Local\\PipeStoryCollectorStop");
const RUN_MUTEX: PCWSTR = w!("Local\\PipeStoryCollectorRunning");

static POWER_EVENT: AtomicBool = AtomicBool::new(false);

pub enum Wake {
    Timeout,
    Stop,
}

pub struct Win {
    stop: HANDLE,
    mutex: HANDLE,
    pub power_registered: bool,
}

unsafe extern "system" fn power_callback(_ctx: *const c_void, kind: u32, _setting: *const c_void) -> u32 {
    if kind == PBT_APMSUSPEND || kind == PBT_APMRESUMEAUTOMATIC || kind == PBT_APMRESUMESUSPEND {
        POWER_EVENT.store(true, Ordering::SeqCst);
    }
    0
}

unsafe extern "system" fn ctrl_handler(_ctrl: u32) -> BOOL {
    let _ = signal_stop();
    BOOL(1)
}

impl Win {
    /// Claim the single-instance mutex, create the stop event, register for
    /// suspend/resume notifications.
    pub fn start() -> Result<Win, String> {
        unsafe {
            let mutex = CreateMutexW(None, true, RUN_MUTEX).map_err(|e| format!("CreateMutexW: {e}"))?;
            if GetLastError() == ERROR_ALREADY_EXISTS {
                let _ = CloseHandle(mutex);
                return Err("another pipestory-collector is already running".into());
            }
            let stop = CreateEventW(None, true, false, STOP_EVENT).map_err(|e| format!("CreateEventW: {e}"))?;
            let _ = ResetEvent(stop);
            let params = Box::leak(Box::new(DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS {
                Callback: Some(power_callback),
                Context: std::ptr::null_mut(),
            }));
            let mut reg: *mut c_void = std::ptr::null_mut();
            let rc = PowerRegisterSuspendResumeNotification(DEVICE_NOTIFY_CALLBACK, HANDLE(params as *mut _ as *mut c_void), &mut reg);
            Ok(Win {
                stop,
                mutex,
                power_registered: rc.is_ok(),
            })
        }
    }

    /// Sleep for `d`, returning early if a stop was requested.
    pub fn wait(&self, d: Duration) -> Wake {
        let r = unsafe { WaitForSingleObject(self.stop, d.as_millis().min(u32::MAX as u128 - 1) as u32) };
        if r == WAIT_OBJECT_0 {
            Wake::Stop
        } else {
            Wake::Timeout
        }
    }

    /// True if a suspend or resume notification arrived since the last call.
    pub fn take_power_event(&self) -> bool {
        POWER_EVENT.swap(false, Ordering::SeqCst)
    }

    pub fn sample(&self) -> Sample {
        sample_now()
    }
}

/// What is in front right now (also usable without a running collector).
pub fn sample_now() -> Sample {
    {
        unsafe {
            let idle_secs = idle_seconds();
            let mut locked = input_desktop_locked();
            let hwnd = GetForegroundWindow();
            if hwnd.0.is_null() {
                return Sample {
                    exe: None,
                    title: None,
                    exe_path: None,
                    idle_secs,
                    locked,
                };
            }
            let mut pid = 0u32;
            GetWindowThreadProcessId(hwnd, Some(&mut pid));
            let mut exe_path = exe_full_path(pid);
            let mut exe = exe_path.as_deref().map(basename).or_else(|| toolhelp_name(pid));
            if exe
                .as_deref()
                .map(|e| e.eq_ignore_ascii_case("ApplicationFrameHost.exe"))
                .unwrap_or(false)
            {
                if let Some(child) = uwp_child_pid(hwnd, pid) {
                    if let Some(real) = exe_name(child) {
                        exe = Some(real);
                        exe_path = exe_full_path(child);
                    }
                }
            }
            if exe.as_deref().map(|e| e.eq_ignore_ascii_case("LockApp.exe")).unwrap_or(false) {
                locked = true;
            }
            Sample {
                exe,
                title: window_text(hwnd),
                exe_path,
                idle_secs,
                locked,
            }
        }
    }
}

impl Drop for Win {
    fn drop(&mut self) {
        unsafe {
            let _ = CloseHandle(self.stop);
            let _ = CloseHandle(self.mutex);
        }
    }
}

/// Ask a running collector to stop. Errors if none is running.
pub fn signal_stop() -> Result<(), String> {
    unsafe {
        let ev = OpenEventW(EVENT_MODIFY_STATE, false, STOP_EVENT).map_err(|_| "pipestory-collector is not running".to_string())?;
        let r = SetEvent(ev).map_err(|e| format!("SetEvent: {e}"));
        let _ = CloseHandle(ev);
        r
    }
}

pub fn is_running() -> bool {
    unsafe {
        match OpenMutexW(SYNCHRONIZATION_SYNCHRONIZE, false, RUN_MUTEX) {
            Ok(h) => {
                let _ = CloseHandle(h);
                true
            }
            Err(_) => false,
        }
    }
}

/// Make stdout visible for `--console` and CLI commands of this GUI-subsystem
/// binary: keep redirected handles, else attach to the parent console, else
/// (when `alloc`) open a new console window.
pub fn attach_console(alloc: bool, ctrl_c_stops: bool) {
    unsafe {
        let has_out = GetStdHandle(STD_OUTPUT_HANDLE)
            .map(|h| !h.is_invalid() && !h.0.is_null())
            .unwrap_or(false);
        if !has_out && AttachConsole(ATTACH_PARENT_PROCESS).is_err() && alloc {
            let _ = AllocConsole();
        }
        if ctrl_c_stops {
            let _ = SetConsoleCtrlHandler(Some(ctrl_handler), true);
        }
    }
}

unsafe fn idle_seconds() -> u64 {
    let mut lii = LASTINPUTINFO {
        cbSize: std::mem::size_of::<LASTINPUTINFO>() as u32,
        dwTime: 0,
    };
    if GetLastInputInfo(&mut lii).as_bool() {
        (GetTickCount().wrapping_sub(lii.dwTime) / 1000) as u64
    } else {
        0
    }
}

/// The workstation is locked (or on the secure desktop) when the input desktop
/// cannot be opened or is not "Default".
unsafe fn input_desktop_locked() -> bool {
    const DESKTOP_READOBJECTS: u32 = 0x0001;
    match OpenInputDesktop(DESKTOP_CONTROL_FLAGS(0), false, DESKTOP_ACCESS_FLAGS(DESKTOP_READOBJECTS)) {
        Err(_) => true,
        Ok(desk) => {
            let mut buf = [0u16; 64];
            let mut needed = 0u32;
            let ok = GetUserObjectInformationW(
                HANDLE(desk.0),
                UOI_NAME,
                Some(buf.as_mut_ptr() as *mut c_void),
                (buf.len() * 2) as u32,
                Some(&mut needed),
            )
            .is_ok();
            let _ = CloseDesktop(desk);
            if !ok {
                return false;
            }
            let len = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
            !String::from_utf16_lossy(&buf[..len]).eq_ignore_ascii_case("Default")
        }
    }
}

/// A visible top-level window whose title contains `needle` (case-insensitive),
/// with its exe and title (`pipestory-collector shot --window`, tests).
pub fn find_window(needle: &str) -> Option<(HWND, Option<String>, Option<String>)> {
    struct Find {
        needle: String,
        found: Option<HWND>,
    }
    unsafe extern "system" fn each(hwnd: HWND, l: LPARAM) -> BOOL {
        let f = &mut *(l.0 as *mut Find);
        if windows::Win32::UI::WindowsAndMessaging::IsWindowVisible(hwnd).as_bool() {
            if let Some(t) = window_text(hwnd) {
                if t.to_lowercase().contains(&f.needle) {
                    f.found = Some(hwnd);
                    return BOOL(0);
                }
            }
        }
        BOOL(1)
    }
    let mut f = Find {
        needle: needle.to_lowercase(),
        found: None,
    };
    unsafe {
        let _ = windows::Win32::UI::WindowsAndMessaging::EnumWindows(Some(each), LPARAM(&mut f as *mut Find as isize));
        let hwnd = f.found?;
        let mut pid = 0u32;
        GetWindowThreadProcessId(hwnd, Some(&mut pid));
        Some((hwnd, exe_name(pid), window_text(hwnd)))
    }
}

unsafe fn window_text(hwnd: HWND) -> Option<String> {
    let len = GetWindowTextLengthW(hwnd);
    if len <= 0 {
        return None;
    }
    let mut buf = vec![0u16; len as usize + 1];
    let n = GetWindowTextW(hwnd, &mut buf);
    if n <= 0 {
        return None;
    }
    Some(String::from_utf16_lossy(&buf[..n as usize]))
}

fn basename(path: &str) -> String {
    path.rsplit(['\\', '/']).next().unwrap_or(path).to_string()
}

/// Exe file name for a PID. Uses QueryFullProcessImageNameW; on access denied
/// (protected or some elevated processes) falls back to a ToolHelp snapshot,
/// which reports the exe name of every process.
unsafe fn exe_name(pid: u32) -> Option<String> {
    if pid == 0 {
        return None;
    }
    exe_full_path(pid).as_deref().map(basename).or_else(|| toolhelp_name(pid))
}

unsafe fn exe_full_path(pid: u32) -> Option<String> {
    if pid == 0 {
        return None;
    }
    let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
    let mut buf = [0u16; 1024];
    let mut len = buf.len() as u32;
    let ok = QueryFullProcessImageNameW(h, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut len).is_ok();
    let _ = CloseHandle(h);
    (ok && len > 0).then(|| String::from_utf16_lossy(&buf[..len as usize]))
}

unsafe fn toolhelp_name(pid: u32) -> Option<String> {
    let snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0).ok()?;
    let mut entry = PROCESSENTRY32W {
        dwSize: std::mem::size_of::<PROCESSENTRY32W>() as u32,
        ..Default::default()
    };
    let mut found = None;
    let mut more = Process32FirstW(snap, &mut entry).is_ok();
    while more {
        if entry.th32ProcessID == pid {
            let len = entry.szExeFile.iter().position(|&c| c == 0).unwrap_or(entry.szExeFile.len());
            found = Some(String::from_utf16_lossy(&entry.szExeFile[..len]));
            break;
        }
        more = Process32NextW(snap, &mut entry).is_ok();
    }
    let _ = CloseHandle(snap);
    found
}

struct ChildSearch {
    host_pid: u32,
    found: Option<u32>,
}

unsafe extern "system" fn enum_child(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let search = &mut *(lparam.0 as *mut ChildSearch);
    let mut pid = 0u32;
    GetWindowThreadProcessId(hwnd, Some(&mut pid));
    if pid != 0 && pid != search.host_pid {
        search.found = Some(pid);
        return BOOL(0);
    }
    BOOL(1)
}

/// UWP apps are hosted by ApplicationFrameHost.exe; the real app owns a child
/// window (Windows.UI.Core.CoreWindow) with a different PID.
unsafe fn uwp_child_pid(hwnd: HWND, host_pid: u32) -> Option<u32> {
    let mut search = ChildSearch { host_pid, found: None };
    let _ = EnumChildWindows(hwnd, Some(enum_child), LPARAM(&mut search as *mut ChildSearch as isize));
    search.found
}
