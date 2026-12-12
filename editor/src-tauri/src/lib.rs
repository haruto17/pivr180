mod captures;
mod certs;
mod correction;
mod equirect;
mod export;
mod import;
mod server;
mod storage;
mod video_equirect;
mod video_export;
mod video_frames;

use base64::Engine;
use captures::Side;
use correction::{CaptureCorrection, CorrectionOverride, ImageCircle, StereoCorrection};
use server::ServerStatus;
use std::net::{Ipv4Addr, SocketAddr};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use storage::{StoragePaths, StorageSettings};
use tauri::{AppHandle, Emitter, Manager};

fn settings_path(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_config_dir()
        .map(|dir| dir.join("settings.json"))
        .map_err(|e| e.to_string())
}

#[tauri::command]
async fn get_storage_settings(app: AppHandle) -> Result<StoragePaths, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::load(&path, &home)
            .map(|settings| settings.paths())
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_storage_settings(app: AppHandle, root: PathBuf) -> Result<StoragePaths, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::change_root(root, &path, &home)
            .map(|settings| settings.paths())
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn list_captures(app: AppHandle) -> Result<Vec<captures::CaptureSummary>, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        captures::list_captures(&settings.captures_dir()).map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn capture_thumbnail(app: AppHandle, id: String, side: Side) -> Result<String, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    let cache_dir = app.path().app_cache_dir().map_err(|e| e.to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        let cached = captures::thumbnail(&settings.captures_dir(), &cache_dir, &id, side)
            .map_err(|e| e.to_string())?;
        let jpeg = std::fs::read(cached).map_err(|e| e.to_string())?;
        Ok(format!(
            "data:image/jpeg;base64,{}",
            base64::engine::general_purpose::STANDARD.encode(jpeg)
        ))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct CapturePreview {
    data_url: String,
    width: u32,
    height: u32,
}

#[tauri::command]
async fn capture_preview(app: AppHandle, id: String, side: Side) -> Result<CapturePreview, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    let cache_dir = app.path().app_cache_dir().map_err(|e| e.to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        let preview = captures::preview(&settings.captures_dir(), &cache_dir, &id, side)
            .map_err(|e| e.to_string())?;
        let jpeg = std::fs::read(preview.path).map_err(|e| e.to_string())?;
        Ok(CapturePreview {
            data_url: format!(
                "data:image/jpeg;base64,{}",
                base64::engine::general_purpose::STANDARD.encode(jpeg)
            ),
            width: preview.width,
            height: preview.height,
        })
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_import_host(app: AppHandle) -> Result<String, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::load(&path, &home)
            .map(|settings| settings.host)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_import_host(app: AppHandle, host: String) -> Result<String, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::change_host(&host, &path, &home)
            .map(|settings| settings.host)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_delete_after_import(app: AppHandle) -> Result<bool, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::load(&path, &home)
            .map(|settings| settings.delete_after_import)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_delete_after_import(app: AppHandle, enabled: bool) -> Result<bool, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::change_delete_after_import(enabled, &path, &home)
            .map(|settings| settings.delete_after_import)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_export_eye_size(app: AppHandle) -> Result<u32, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::load(&path, &home)
            .map(|settings| settings.export_eye_size)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_export_eye_size(app: AppHandle, size: u32) -> Result<u32, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        StorageSettings::change_export_eye_size(size, &path, &home)
            .map(|settings| settings.export_eye_size)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn import_captures(app: AppHandle) -> Result<import::ImportResult, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        import::import_captures(
            &import::remote_source(&settings.host),
            &settings.captures_dir(),
            settings.delete_after_import,
        )
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_device_correction(app: AppHandle) -> Result<StereoCorrection, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        correction::load_device_default(&settings.corrections_dir()).map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_device_correction(
    app: AppHandle,
    left: ImageCircle,
    right: ImageCircle,
) -> Result<StereoCorrection, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        let dir = settings.corrections_dir();
        correction::save_device_default(&dir, StereoCorrection { left, right })
            .and_then(|()| correction::load_device_default(&dir))
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_capture_correction(app: AppHandle, id: String) -> Result<CaptureCorrection, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        correction::load_capture_correction(&settings.corrections_dir(), &id)
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn set_capture_correction(
    app: AppHandle,
    id: String,
    left: Option<ImageCircle>,
    right: Option<ImageCircle>,
) -> Result<CaptureCorrection, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        let dir = settings.corrections_dir();
        correction::save_capture_override(&dir, &id, CorrectionOverride { left, right })
            .and_then(|()| correction::load_capture_correction(&dir, &id))
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn clear_capture_correction(app: AppHandle, id: String) -> Result<CaptureCorrection, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        let dir = settings.corrections_dir();
        correction::clear_capture_override(&dir, &id)
            .and_then(|()| correction::load_capture_correction(&dir, &id))
            .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[derive(Clone, serde::Serialize)]
struct ExportProgress {
    id: String,
    done: usize,
    total: usize,
}

#[tauri::command]
async fn export_capture(app: AppHandle, id: String) -> Result<PathBuf, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let path = settings_path(&app)?;
    tauri::async_runtime::spawn_blocking(move || {
        let settings = StorageSettings::load(&path, &home).map_err(|e| e.to_string())?;
        captures::validate_id(&id).map_err(|e| e.to_string())?;
        if captures::is_video_capture(&settings.captures_dir().join(&id)) {
            let ffmpeg = video_export::ffmpeg_path().map_err(|e| e.to_string())?;
            return video_export::export_video(
                &settings.captures_dir(),
                &settings.corrections_dir(),
                &settings.exports_dir(),
                &id,
                &ffmpeg,
                video_equirect::VIDEO_EYE_SIZE,
                |done, total| {
                    let progress = ExportProgress {
                        id: id.clone(),
                        done,
                        total,
                    };
                    let _ = app.emit("export-progress", progress);
                },
            )
            .map_err(|e| e.to_string());
        }
        export::export_capture(
            &settings.captures_dir(),
            &settings.corrections_dir(),
            &settings.exports_dir(),
            &id,
            settings.export_eye_size,
        )
        .map_err(|e| e.to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn get_viewer_server_status(status: tauri::State<'_, ServerStatus>) -> ServerStatus {
    status.inner().clone()
}

fn local_host_name() -> Option<String> {
    // Not hostname::get() first: on macOS it can differ from the LocalHostName that Bonjour advertises as <name>.local.
    Command::new("scutil")
        .args(["--get", "LocalHostName"])
        .stdin(Stdio::null())
        .output()
        .ok()
        .filter(|output| output.status.success())
        .map(|output| String::from_utf8_lossy(&output.stdout).trim().to_string())
        .filter(|name| !name.is_empty())
        .or_else(|| hostname::get().ok()?.into_string().ok())
}

fn start_viewer_server(app: &AppHandle) -> Result<Vec<String>, String> {
    let home = app.path().home_dir().map_err(|e| e.to_string())?;
    let cert_dir = app
        .path()
        .app_config_dir()
        .map_err(|e| e.to_string())?
        .join("certs");
    let hostname = local_host_name();
    let hostname = hostname.as_deref();
    certs::ensure_certificate(
        &cert_dir,
        &certs::cert_names(server::local_domain(hostname), certs::lan_ip()),
        certs::run_mkcert,
    )?;
    let router = server::router::<server::ViewerAssets>(settings_path(app)?, home);
    let addr = SocketAddr::from((Ipv4Addr::UNSPECIFIED, server::PORT));
    let local_addr = tauri::async_runtime::block_on(server::serve(&cert_dir, addr, router))?;
    Ok(server::viewer_urls(hostname, local_addr.port()))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let status = match start_viewer_server(app.handle()) {
                Ok(urls) => ServerStatus::running(urls),
                Err(error) => ServerStatus::failed(error),
            };
            app.manage(status);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_storage_settings,
            set_storage_settings,
            list_captures,
            capture_thumbnail,
            capture_preview,
            get_import_host,
            set_import_host,
            get_delete_after_import,
            set_delete_after_import,
            get_export_eye_size,
            set_export_eye_size,
            import_captures,
            get_device_correction,
            set_device_correction,
            get_capture_correction,
            set_capture_correction,
            clear_capture_correction,
            export_capture,
            get_viewer_server_status
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tests {
    #[test]
    fn tauri_config_has_app_identity() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        assert_eq!(config["identifier"], "com.haruto17.pivr180.editor");
        assert_eq!(config["productName"], "pivr180 editor");
    }

    #[test]
    fn release_build_builds_the_viewer_before_the_editor() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        assert_eq!(
            config["build"]["beforeBuildCommand"],
            "pnpm --dir ../viewer build && pnpm build"
        );
    }
}
