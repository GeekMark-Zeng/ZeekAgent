pub mod transport;

#[cfg(feature = "desktop")]
pub mod commands;

#[cfg(feature = "desktop")]
pub fn run() {
    use tauri::Manager;
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let config = app.path().app_config_dir()?.join("connection.json");
            app.manage(commands::BridgeState::new(config)?);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::service_request,
            commands::subscribe_events,
            commands::cancel_request,
            commands::connection,
            commands::upload_file,
            commands::download_file,
            commands::choose_directory,
            commands::open_external
        ])
        .run(tauri::generate_context!())
        .expect("Unable to run ZeekAgent Studio");
}
