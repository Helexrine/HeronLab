use std::collections::{BTreeSet, VecDeque};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

static PICKER_IN_FLIGHT: AtomicBool = AtomicBool::new(false);

struct PickerGuard;

impl PickerGuard {
    fn try_acquire() -> Option<Self> {
        PICKER_IN_FLIGHT
            .compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire)
            .ok()
            .map(|_| Self)
    }
}

impl Drop for PickerGuard {
    fn drop(&mut self) {
        PICKER_IN_FLIGHT.store(false, Ordering::Release);
    }
}

use tauri::Manager;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

struct BackendState {
    base_url: String,
    child: Arc<Mutex<Option<CommandChild>>>,
    startup: Arc<Mutex<Startup>>,
}

/// 模块的安装和卸载在重启后生效。先结束后端，新的程序启动时才能替换模块文件。
#[tauri::command]
fn restart_app(app: tauri::AppHandle, state: tauri::State<'_, BackendState>) {
    kill_sidecar(&state.child);
    app.restart();
}

#[tauri::command]
fn get_backend_url(state: tauri::State<'_, BackendState>) -> String {
    state.base_url.clone()
}

#[tauri::command]
fn send_notification(app: tauri::AppHandle, title: String, body: Option<String>) -> bool {
    use tauri_plugin_notification::NotificationExt;

    let clean_title = title.trim();
    if clean_title.is_empty() {
        return false;
    }
    let mut builder = app.notification().builder().title(clean_title);
    if let Some(clean_body) = body.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        builder = builder.body(clean_body);
    }
    #[cfg(target_os = "windows")]
    {
        builder = builder.sound("Default");
    }
    builder.show().is_ok()
}

#[tauri::command]
fn list_system_fonts() -> Vec<String> {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        let ps_script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Add-Type -AssemblyName System.Drawing; (New-Object System.Drawing.Text.InstalledFontCollection).Families | ForEach-Object { $_.Name }";
        if let Ok(output) = std::process::Command::new("powershell")
            .args(["-NoProfile", "-NonInteractive", "-Command", ps_script])
            .creation_flags(CREATE_NO_WINDOW)
            .output()
        {
            if output.status.success() {
                let text = String::from_utf8_lossy(&output.stdout);
                let mut set = BTreeSet::new();
                for line in text.lines() {
                    let trimmed = line.trim();
                    if !trimmed.is_empty() {
                        set.insert(trimmed.to_string());
                    }
                }
                return set.into_iter().collect();
            }
        }
    }
    Vec::new()
}

#[tauri::command]
async fn pick_folder(initial_dir: Option<String>) -> Option<String> {
    let Some(_guard) = PickerGuard::try_acquire() else {
        return None;
    };
    tauri::async_runtime::spawn_blocking(move || {
        #[cfg(target_os = "windows")]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x08000000;
            let ps_script = r#"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
$dlg = New-Object System.Windows.Forms.FolderBrowserDialog
$dlg.AutoUpgradeEnabled = $true
$dlg.UseDescriptionForTitle = $true
$init = $env:HERON_PICK_INITIAL_DIR
if ($init -and (Test-Path -LiteralPath $init -PathType Container)) {
    $dlg.SelectedPath = $init
}
if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK -and $dlg.SelectedPath) {
    [Console]::Out.Write($dlg.SelectedPath)
}
"#;
            let mut cmd = std::process::Command::new("powershell");
            cmd.args(["-Sta", "-NoProfile", "-NonInteractive", "-Command", ps_script])
                .creation_flags(CREATE_NO_WINDOW);
            if let Some(dir) = initial_dir.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
                cmd.env("HERON_PICK_INITIAL_DIR", dir);
            }
            if let Ok(output) = cmd.output() {
                if output.status.success() {
                    let text = String::from_utf8_lossy(&output.stdout).trim().to_string();
                    if !text.is_empty() {
                        return Some(text);
                    }
                }
            }
        }
        #[cfg(not(target_os = "windows"))]
        {
            let _ = initial_dir;
        }
        None
    })
    .await
    .ok()
    .flatten()
}

#[tauri::command]
async fn pick_file(
    title: Option<String>,
    extensions: Option<Vec<String>>,
    initial_dir: Option<String>,
) -> Option<String> {
    let Some(_guard) = PickerGuard::try_acquire() else {
        return None;
    };
    tauri::async_runtime::spawn_blocking(move || {
        #[cfg(target_os = "windows")]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x08000000;
            let ps_script = r#"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.CheckFileExists = $true
$dlg.Multiselect = $false
$title = $env:HERON_PICK_TITLE
if ($title) {
    $dlg.Title = $title
}
$exts = $env:HERON_PICK_EXTENSIONS
if ($exts) {
    $patterns = ($exts -split ';' | Where-Object { $_ } | ForEach-Object { "*.$_" }) -join ';'
    if ($patterns) {
        $dlg.Filter = "Files ($patterns)|$patterns|All Files (*.*)|*.*"
    }
}
$init = $env:HERON_PICK_INITIAL_DIR
if ($init -and (Test-Path -LiteralPath $init -PathType Container)) {
    $dlg.InitialDirectory = $init
}
if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK -and $dlg.FileName) {
    [Console]::Out.Write($dlg.FileName)
}
"#;
            let mut cmd = std::process::Command::new("powershell");
            cmd.args(["-Sta", "-NoProfile", "-NonInteractive", "-Command", ps_script])
                .creation_flags(CREATE_NO_WINDOW);
            if let Some(title) = title.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
                cmd.env("HERON_PICK_TITLE", title);
            }
            if let Some(exts) = extensions.as_ref() {
                let joined = exts
                    .iter()
                    .map(|ext| {
                        ext.trim()
                            .trim_start_matches('.')
                            .chars()
                            .filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-')
                            .collect::<String>()
                    })
                    .filter(|ext| !ext.is_empty())
                    .collect::<Vec<_>>()
                    .join(";");
                if !joined.is_empty() {
                    cmd.env("HERON_PICK_EXTENSIONS", joined);
                }
            }
            if let Some(dir) = initial_dir.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
                cmd.env("HERON_PICK_INITIAL_DIR", dir);
            }
            if let Ok(output) = cmd.output() {
                if output.status.success() {
                    let text = String::from_utf8_lossy(&output.stdout).trim().to_string();
                    if !text.is_empty() {
                        return Some(text);
                    }
                }
            }
        }
        #[cfg(not(target_os = "windows"))]
        {
            let _ = (title, extensions, initial_dir);
        }
        None
    })
    .await
    .ok()
    .flatten()
}

fn resolve_data_root(pointer_dir: &std::path::Path) -> std::path::PathBuf {
    let pointer_file = pointer_dir.join("data_root_pointer.json");
    if let Ok(content) = std::fs::read_to_string(&pointer_file) {
        if let Ok(json) = serde_json::from_str::<serde_json::Value>(&content) {
            if let Some(raw_path) = json
                .get("data_root")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                let candidate = std::path::PathBuf::from(raw_path);
                if candidate.is_dir() {
                    return candidate;
                }
            }
        }
    }
    pointer_dir.join("heron_data")
}

fn find_free_port() -> u16 {
    if let Ok(listener) = TcpListener::bind("127.0.0.1:0") {
        if let Ok(addr) = listener.local_addr() {
            return addr.port();
        }
    }
    8787
}

/// 后端启动到哪一步，开屏页按它走进度条。
#[derive(Clone, Copy, PartialEq, serde::Serialize)]
#[serde(rename_all = "lowercase")]
enum Stage {
    /// 后端程序解压并启动 Python。
    Boot,
    /// 加载后端代码与数据。
    Data,
    Ready,
    Failed,
}

struct Startup {
    stage: Stage,
    since: Instant,
    boot_ms: u64,
    /// 上次启动两个阶段的用时，用来估计进度。
    last_boot_ms: u64,
    last_data_ms: u64,
    errors: VecDeque<String>,
}

impl Startup {
    fn new() -> Self {
        Self {
            stage: Stage::Boot,
            since: Instant::now(),
            boot_ms: 0,
            last_boot_ms: 0,
            last_data_ms: 0,
            errors: VecDeque::new(),
        }
    }

    fn stage_ms(&self) -> u64 {
        self.since.elapsed().as_millis() as u64
    }

    fn fail(&mut self, message: String) {
        self.errors.push_back(message);
        self.stage = Stage::Failed;
    }
}

#[derive(serde::Serialize)]
struct StartupStatus {
    stage: Stage,
    stage_ms: u64,
    last_boot_ms: u64,
    last_data_ms: u64,
    detail: String,
}

#[tauri::command]
fn backend_status(state: tauri::State<'_, BackendState>) -> StartupStatus {
    let startup = state.startup.lock().unwrap_or_else(|e| e.into_inner());
    StartupStatus {
        stage: startup.stage,
        stage_ms: startup.stage_ms(),
        last_boot_ms: startup.last_boot_ms,
        last_data_ms: startup.last_data_ms,
        detail: startup.errors.iter().cloned().collect::<Vec<_>>().join("\n"),
    }
}

/// 窗口先隐藏，开屏页画好后才显示，避免先闪一块空白。
#[tauri::command]
fn show_main_window(window: tauri::WebviewWindow) {
    let _ = window.show();
}

const STARTUP_LOG: &str = "startup.log";

/// 日志每行是一次启动：`boot_ms=… data_ms=…`。
fn parse_startup_line(line: &str) -> Option<(u64, u64)> {
    let mut parts = line.split_whitespace();
    let boot = parts.next()?.strip_prefix("boot_ms=")?.parse().ok()?;
    let data = parts.next()?.strip_prefix("data_ms=")?.parse().ok()?;
    Some((boot, data))
}

fn record_startup(log: &std::path::Path, boot_ms: u64, data_ms: u64) {
    let old = std::fs::read_to_string(log).unwrap_or_default();
    let mut lines: Vec<&str> = old.lines().collect();
    let line = format!("boot_ms={boot_ms} data_ms={data_ms}");
    lines.push(&line);
    let from = lines.len().saturating_sub(50);
    let _ = std::fs::write(log, lines[from..].join("\n") + "\n");
}

/// 后台等端口可连；窗口不在这里等，所以开屏页能画出来。
fn watch_port(port: u16, startup: Arc<Mutex<Startup>>, log: std::path::PathBuf) {
    std::thread::spawn(move || loop {
        let connected = TcpStream::connect(("127.0.0.1", port)).is_ok();
        {
            let Ok(mut s) = startup.lock() else { return };
            if s.stage == Stage::Failed {
                return;
            }
            if connected {
                let (boot_ms, data_ms) = match s.stage {
                    Stage::Data => (s.boot_ms, s.stage_ms()),
                    _ => (s.stage_ms(), 0),
                };
                s.stage = Stage::Ready;
                record_startup(&log, boot_ms, data_ms);
                return;
            }
        }
        std::thread::sleep(Duration::from_millis(150));
    });
}

fn kill_sidecar(child_slot: &Arc<Mutex<Option<CommandChild>>>) {
    if let Ok(mut guard) = child_slot.lock() {
        if let Some(child) = guard.take() {
            let pid = child.pid();
            #[cfg(target_os = "windows")]
            {
                use std::os::windows::process::CommandExt;
                const CREATE_NO_WINDOW: u32 = 0x08000000;
                let _ = std::process::Command::new("taskkill")
                    .args(["/PID", &pid.to_string(), "/T", "/F"])
                    .creation_flags(CREATE_NO_WINDOW)
                    .status();
            }
            let _ = child.kill();
        }
    }
}

/// Tauri 默认只给窗口设一张 256 像素的图标，再由系统缩小，标题栏里会糊。
/// 这里按窗口所在屏幕的缩放比例，从程序自带的 icon.ico 中取对应尺寸的图。
#[cfg(target_os = "windows")]
fn apply_window_icons(window: &tauri::WebviewWindow) {
    use std::ffi::c_void;

    const APP_ICON_ID: usize = 32512; // tauri-build 写入 exe 的图标编号
    const IMAGE_ICON: u32 = 1;
    const WM_SETICON: u32 = 0x0080;
    const ICON_SMALL: usize = 0;
    const ICON_BIG: usize = 1;

    #[link(name = "kernel32")]
    extern "system" {
        fn GetModuleHandleW(name: *const u16) -> *mut c_void;
    }
    #[link(name = "user32")]
    extern "system" {
        fn LoadImageW(
            instance: *mut c_void,
            name: *const u16,
            kind: u32,
            width: i32,
            height: i32,
            flags: u32,
        ) -> *mut c_void;
        fn SendMessageW(hwnd: *mut c_void, msg: u32, wparam: usize, lparam: isize) -> isize;
    }

    let (Ok(hwnd), Ok(scale)) = (window.hwnd(), window.scale_factor()) else {
        return;
    };
    // 标题栏用 16，任务栏用 24（都是 100% 缩放时的尺寸）。
    for (kind, base) in [(ICON_SMALL, 16.0), (ICON_BIG, 24.0)] {
        let size = (base * scale).round() as i32;
        // SAFETY: 句柄来自当前进程与存活的窗口；图标随进程结束释放。
        unsafe {
            let icon = LoadImageW(
                GetModuleHandleW(std::ptr::null()),
                APP_ICON_ID as *const u16,
                IMAGE_ICON,
                size,
                size,
                0,
            );
            if !icon.is_null() {
                SendMessageW(hwnd.0 as *mut c_void, WM_SETICON, kind, icon as isize);
            }
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let child_slot: Arc<Mutex<Option<CommandChild>>> = Arc::new(Mutex::new(None));
    let child_slot_for_exit = Arc::clone(&child_slot);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_notification::init())
        .setup(move |app| {
            #[cfg(target_os = "windows")]
            for window in app.webview_windows().values() {
                apply_window_icons(window);
            }

            let dev_backend_running =
                cfg!(debug_assertions) && TcpStream::connect(("127.0.0.1", 8787)).is_ok();

            let startup = Arc::new(Mutex::new(Startup::new()));
            let port = if dev_backend_running {
                if let Ok(mut s) = startup.lock() {
                    s.stage = Stage::Ready;
                }
                8787
            } else {
                let p = find_free_port();
                let pointer_dir = app
                    .path()
                    .app_local_data_dir()
                    .unwrap_or_else(|_| std::env::current_dir().unwrap_or_default());
                let _ = std::fs::create_dir_all(&pointer_dir);
                let data_root = resolve_data_root(&pointer_dir);
                let _ = std::fs::create_dir_all(&data_root);

                let log = pointer_dir.join(STARTUP_LOG);
                let last = std::fs::read_to_string(&log)
                    .ok()
                    .and_then(|text| text.lines().rev().find_map(parse_startup_line));
                if let (Some((boot, data)), Ok(mut s)) = (last, startup.lock()) {
                    s.last_boot_ms = boot;
                    s.last_data_ms = data;
                }

                let spawned = app.shell().sidecar("heron-backend").and_then(|sidecar| {
                    sidecar
                        .args(["--host", "127.0.0.1", "--port", &p.to_string()])
                        .env("HERON_DATA_ROOT", data_root.to_string_lossy().to_string())
                        .env("HERON_POINTER_DIR", pointer_dir.to_string_lossy().to_string())
                        .spawn()
                });

                match spawned {
                    Ok((mut events, child)) => {
                        if let Ok(mut guard) = child_slot.lock() {
                            *guard = Some(child);
                        }
                        let seen = Arc::clone(&startup);
                        // 一直读到后端退出：取阶段标记，启动失败时留下最后几行错误。
                        tauri::async_runtime::spawn(async move {
                            while let Some(event) = events.recv().await {
                                let Ok(mut s) = seen.lock() else { break };
                                if s.stage == Stage::Ready {
                                    continue;
                                }
                                match event {
                                    CommandEvent::Stdout(line) => {
                                        if s.stage == Stage::Boot
                                            && String::from_utf8_lossy(&line)
                                                .contains("[HeronLab] stage: data")
                                        {
                                            s.boot_ms = s.stage_ms();
                                            s.stage = Stage::Data;
                                            s.since = Instant::now();
                                        }
                                    }
                                    CommandEvent::Stderr(line) => {
                                        let text = String::from_utf8_lossy(&line).trim().to_string();
                                        if !text.is_empty() {
                                            if s.errors.len() >= 6 {
                                                s.errors.pop_front();
                                            }
                                            s.errors.push_back(text);
                                        }
                                    }
                                    CommandEvent::Terminated(end) => {
                                        let code = end.code.map_or("?".into(), |c| c.to_string());
                                        s.fail(format!("exit code {code}"));
                                    }
                                    _ => {}
                                }
                            }
                        });
                        watch_port(p, Arc::clone(&startup), log);
                    }
                    Err(err) => {
                        if let Ok(mut s) = startup.lock() {
                            s.fail(err.to_string());
                        }
                    }
                }
                p
            };

            app.manage(BackendState {
                base_url: format!("http://127.0.0.1:{}", port),
                child: Arc::clone(&child_slot),
                startup,
            });

            // 开屏页万一没能叫出窗口，这里兜底。
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_secs(3));
                for window in handle.webview_windows().values() {
                    let _ = window.show();
                }
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_backend_url,
            send_notification,
            list_system_fonts,
            pick_folder,
            pick_file,
            restart_app,
            backend_status,
            show_main_window
        ])
        .build(tauri::generate_context!())
        .expect("error while building HeronLab Tauri application");

    app.run(move |_app_handle, event| match event {
        tauri::RunEvent::Exit | tauri::RunEvent::ExitRequested { .. } => {
            kill_sidecar(&child_slot_for_exit);
        }
        _ => {}
    });
}
