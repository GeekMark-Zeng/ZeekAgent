pub mod bridge;
pub mod diagnostics;
#[cfg(windows)]
pub mod process_monitor;
pub mod provider_runtime;
pub mod sidecar;
pub mod system_fonts;
pub mod transport;
#[cfg(all(windows, feature = "desktop"))]
pub mod webview_health;

#[cfg(feature = "desktop")]
pub mod commands;

#[cfg(feature = "desktop")]
pub fn run() {
    use tauri::Manager;
    diagnostics::install_panic_hook();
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
            if let Some(log_dir) = paths.log_path.parent() {
                let log = log_dir.join(if cfg!(debug_assertions) {
                    "studio-dev.log"
                } else {
                    "studio.log"
                });
                if let Err(error) = diagnostics::initialize(&log) {
                    eprintln!("Unable to open desktop diagnostic log: {error}");
                }
                #[cfg(windows)]
                if let Err(error) = process_monitor::spawn(&log.with_extension("process.log")) {
                    diagnostics::record(
                        "process_monitor_failed",
                        serde_json::json!({"error": error.to_string()}),
                    );
                }
            }
            app.manage(commands::BridgeState::new(paths)?);
            #[cfg(windows)]
            if let Some(window) = app.get_webview_window("main") {
                if let Err(error) = webview_health::install(&window) {
                    diagnostics::record(
                        "webview_monitor_failed",
                        serde_json::json!({"error": error.to_string()}),
                    );
                }
            }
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
            commands::list_system_fonts,
            commands::open_external,
            commands::record_client_diagnostic
        ])
        .build(tauri::generate_context!())
        .expect("Unable to run ZeekAgent Studio");
    let exiting = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    app.run(move |handle, event| {
        if let tauri::RunEvent::ExitRequested { api, code, .. } = event {
            if code.is_none() || !exiting.load(std::sync::atomic::Ordering::SeqCst) {
                api.prevent_exit();
                if !exiting.swap(true, std::sync::atomic::Ordering::SeqCst) {
                    diagnostics::record(
                        "desktop_exit_requested",
                        serde_json::json!({"code": code}),
                    );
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
