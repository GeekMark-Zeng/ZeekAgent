#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
fn main() {
    #[cfg(windows)]
    if let Some(code) = studio_client::process_monitor::helper_exit_code() {
        std::process::exit(code);
    }
    studio_client::run();
}
