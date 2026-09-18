#[path = "build-support/runtime_resources.rs"]
mod runtime_resources;

fn main() {
    println!("cargo:rerun-if-changed=build-support/runtime_resources.rs");
    // tauri-build does not track the ICO used by the Windows resource compiler.
    println!("cargo:rerun-if-changed=icons/icon.ico");
    if std::env::var_os("CARGO_FEATURE_DESKTOP").is_some() {
        let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").expect("Cargo OUT_DIR"));
        runtime_resources::clear_runtime_copy(&out)
            .expect("Prepare a clean CoreService resource copy");
        tauri_build::build();
    }
}
