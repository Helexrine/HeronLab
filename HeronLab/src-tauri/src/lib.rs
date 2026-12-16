use std::collections::BTreeSet;
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use tauri::Manager;
use tauri_plugin_shell::process::CommandChild;
use tauri_plugin_shell::ShellExt;

struct BackendState {
    base_url: String,
}

#[tauri::command]
fn get_backend_url(state: tauri::State<'_, BackendState>) -> String {
    state.base_url.clone()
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

fn find_free_port() -> u16 {
    if let Ok(listener) = TcpListener::bind("127.0.0.1:0") {
        if let Ok(addr) = listener.local_addr() {
            return addr.port();
        }
    }
    8787
}

fn wait_for_port(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if TcpStream::connect(("127.0.0.1", port)).is_ok() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    false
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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let child_slot: Arc<Mutex<Option<CommandChild>>> = Arc::new(Mutex::new(None));
    let child_slot_for_exit = Arc::clone(&child_slot);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(move |app| {
            let dev_backend_running =
                cfg!(debug_assertions) && TcpStream::connect(("127.0.0.1", 8787)).is_ok();

            let port = if dev_backend_running {
                8787
            } else {
                let p = find_free_port();
                let data_root = app
                    .path()
                    .app_local_data_dir()
                    .unwrap_or_else(|_| std::env::current_dir().unwrap_or_default())
                    .join("heron_data");
                let _ = std::fs::create_dir_all(&data_root);

                let sidecar = app
                    .shell()
                    .sidecar("heron-backend")
                    .expect("failed to resolve heron-backend sidecar")
                    .args(["--host", "127.0.0.1", "--port", &p.to_string()])
                    .env("HERON_DATA_ROOT", data_root.to_string_lossy().to_string());

                let (_rx, child) = sidecar
                    .spawn()
                    .expect("failed to spawn heron-backend sidecar");

                if let Ok(mut guard) = child_slot.lock() {
                    *guard = Some(child);
                }

                let _ = wait_for_port(p, Duration::from_secs(20));
                p
            };

            app.manage(BackendState {
                base_url: format!("http://127.0.0.1:{}", port),
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![get_backend_url, list_system_fonts])
        .build(tauri::generate_context!())
        .expect("error while building HeronLab Tauri application");

    app.run(move |_app_handle, event| match event {
        tauri::RunEvent::Exit | tauri::RunEvent::ExitRequested { .. } => {
            kill_sidecar(&child_slot_for_exit);
        }
        _ => {}
    });
}
