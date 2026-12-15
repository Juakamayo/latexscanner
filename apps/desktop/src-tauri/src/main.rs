#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::env;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use tauri::{Manager, RunEvent};
use uuid::Uuid;

struct BackendState {
    url: String,
    token: String,
    child: Mutex<Option<Child>>,
}

#[derive(Serialize)]
struct ApiAuth {
    url: String,
    token: String,
}

#[tauri::command]
fn api_auth(state: tauri::State<'_, BackendState>) -> ApiAuth {
    ApiAuth {
        url: state.url.clone(),
        token: state.token.clone(),
    }
}

fn pick_port() -> u16 {
    for port in 8765..=8795 {
        if let Ok(listener) = TcpListener::bind(("127.0.0.1", port)) {
            drop(listener);
            return port;
        }
    }
    8765
}

fn find_project_root() -> Option<PathBuf> {
    let mut starts: Vec<PathBuf> = Vec::new();
    if let Ok(explicit) = env::var("LATEXSCANNER_ROOT") {
        starts.push(PathBuf::from(explicit));
    }
    if let Ok(cwd) = env::current_dir() {
        starts.push(cwd);
    }
    if let Ok(exe) = env::current_exe() {
        starts.push(exe);
    }
    for start in starts {
        for ancestor in start.ancestors() {
            if ancestor.join("pyproject.toml").is_file()
                && ancestor.join("src").join("latexscanner").is_dir()
            {
                return Some(ancestor.to_path_buf());
            }
        }
    }
    None
}

fn venv_python(root: &Path) -> Option<PathBuf> {
    let candidates = if cfg!(windows) {
        [
            root.join(".venv").join("Scripts").join("python.exe"),
            root.join("venv").join("Scripts").join("python.exe"),
        ]
    } else {
        [
            root.join(".venv").join("bin").join("python"),
            root.join("venv").join("bin").join("python"),
        ]
    };
    candidates.into_iter().find(|candidate| candidate.is_file())
}

fn sidecar_binary() -> Option<PathBuf> {
    let exe_dir = env::current_exe().ok()?.parent()?.to_path_buf();
    let names = if cfg!(windows) {
        ["latexscanner-backend.exe", "latexscanner-backend"]
    } else {
        ["latexscanner-backend", "latexscanner-backend.exe"]
    };
    names
        .into_iter()
        .map(|name| exe_dir.join(name))
        .find(|candidate| candidate.is_file())
}

fn build_command(port: u16, token: &str) -> Result<Command, String> {
    if let Ok(explicit) = env::var("LATEXSCANNER_BACKEND_BIN") {
        let path = PathBuf::from(explicit);
        if !path.is_file() {
            return Err(format!(
                "LATEXSCANNER_BACKEND_BIN no existe: {}",
                path.display()
            ));
        }
        let mut command = Command::new(path);
        command
            .arg("--port")
            .arg(port.to_string())
            .arg("--token")
            .arg(token);
        return Ok(command);
    }

    if let Some(sidecar) = sidecar_binary() {
        let mut command = Command::new(sidecar);
        command
            .arg("--port")
            .arg(port.to_string())
            .arg("--token")
            .arg(token);
        return Ok(command);
    }

    if let Ok(python) = env::var("LATEXSCANNER_PYTHON") {
        let mut command = Command::new(python);
        command
            .arg("-m")
            .arg("latexscanner.api.server")
            .arg("--port")
            .arg(port.to_string())
            .arg("--token")
            .arg(token);
        if let Some(root) = find_project_root() {
            command.current_dir(root);
        }
        return Ok(command);
    }

    if let Some(root) = find_project_root() {
        if let Some(python) = venv_python(&root) {
            let mut command = Command::new(python);
            command
                .current_dir(&root)
                .arg("-m")
                .arg("latexscanner.api.server")
                .arg("--port")
                .arg(port.to_string())
                .arg("--token")
                .arg(token);
            return Ok(command);
        }
        let mut command = Command::new("uv");
        command
            .current_dir(&root)
            .arg("run")
            .arg("--frozen")
            .arg("--directory")
            .arg(&root)
            .arg("python")
            .arg("-m")
            .arg("latexscanner.api.server")
            .arg("--port")
            .arg(port.to_string())
            .arg("--token")
            .arg(token);
        return Ok(command);
    }

    Err(
        "No se encontró el backend local. Define LATEXSCANNER_BACKEND_BIN o ejecuta \
         'uv run latexscanner serve' manualmente."
            .to_string(),
    )
}

fn spawn_backend(port: u16, token: &str) -> Result<Child, String> {
    let mut command = build_command(port, token)?;
    command
        .env("LATEXSCANNER_API_TOKEN", token)
        .env("LATEXSCANNER_PORT", port.to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    command
        .spawn()
        .map_err(|error| format!("No se pudo lanzar el backend local: {error}"))
}

fn main() {
    let port = pick_port();
    let token = Uuid::new_v4().simple().to_string();
    let url = format!("http://127.0.0.1:{port}");
    let child = match spawn_backend(port, &token) {
        Ok(process) => Some(process),
        Err(error) => {
            eprintln!("{error}");
            None
        }
    };

    let state = BackendState {
        url,
        token,
        child: Mutex::new(child),
    };

    let app = tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![api_auth])
        .build(tauri::generate_context!())
        .expect("error al construir la aplicación de escritorio");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<BackendState>() {
                if let Ok(mut guard) = state.child.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                        let _ = child.wait();
                    }
                }
            }
        }
    });
}
