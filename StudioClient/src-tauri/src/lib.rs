pub mod bridge;
pub mod provider_runtime;
pub mod sidecar;
pub mod system_fonts;
pub mod transport;
pub mod workspace_directories;

#[cfg(feature = "desktop")]
pub mod commands;

#[cfg(feature = "desktop")]
pub fn run() {
    use tauri::Manager;
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let config = app.path().app_config_dir()?.join("connection.json");
            let paths = sidecar::SidecarPaths {
                executable: std::env::current_exe()?
                    .parent()
                    .ok_or("Missing application directory")?
                    .join(if cfg!(windows) {
                        "zeekagent-core.exe"
                    } else {
                        "zeekagent-core"
                    }),
                runtime: app.path().resource_dir()?.join("core-runtime"),
                data_dir: app
                    .path()
                    .app_local_data_dir()?
                    .join(if cfg!(debug_assertions) {
                        "core-dev"
                    } else {
                        "core"
                    }),
                log_path: app.path().app_log_dir()?.join(if cfg!(debug_assertions) {
                    "core-dev.log"
                } else {
                    "core.log"
                }),
                config_path: config,
            };
            let paths = match std::env::var_os("STUDIO_PROFILE_DIR") {
                Some(profile) => paths.with_profile(std::path::Path::new(&profile))?,
                None => paths,
            };
            app.manage(commands::BridgeState::new(paths)?);
            let handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                let state = handle.state::<commands::BridgeState>();
                let _ = state.configure(None, None).await;
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::service_request,
            commands::subscribe_events,
            commands::cancel_request,
            commands::connection,
            commands::provider_runtime,
            commands::upload_file,
            commands::download_file,
            commands::choose_directory,
            commands::inspect_workspace_directories,
            commands::list_system_fonts,
            commands::open_external
        ])
        .build(tauri::generate_context!())
        .expect("Unable to run ZeekAgent Studio");
    let exiting = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    app.run(move |handle, event| {
        if let tauri::RunEvent::ExitRequested { api, code, .. } = event {
            if code.is_none() || !exiting.load(std::sync::atomic::Ordering::SeqCst) {
                api.prevent_exit();
                if !exiting.swap(true, std::sync::atomic::Ordering::SeqCst) {
                    let handle = handle.clone();
                    tauri::async_runtime::spawn(async move {
                        handle.state::<commands::BridgeState>().shutdown().await;
                        handle.exit(0);
                    });
                }
            }
        }
    });
}
