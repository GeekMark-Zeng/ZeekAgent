use std::{fs, io, path::Path};

/// Remove only the generated runtime beside the Cargo output binary.
/// Tauri copies current resources but does not remove files from older builds.
pub fn clear_runtime_copy(out_dir: &Path) -> io::Result<bool> {
    let output = out_dir.canonicalize()?;
    let invalid = || {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "Expected this package's Cargo OUT_DIR",
        )
    };
    let package = output.parent().ok_or_else(invalid)?;
    let build = package.parent().ok_or_else(invalid)?;
    if output.file_name().and_then(|name| name.to_str()) != Some("out")
        || build.file_name().and_then(|name| name.to_str()) != Some("build")
        || !package
            .file_name()
            .and_then(|name| name.to_str())
            .is_some_and(|name| name.starts_with("zeekagent-studio-"))
    {
        return Err(invalid());
    }
    let profile = build.parent().ok_or_else(invalid)?;
    let runtime = profile.join("core-runtime");
    let metadata = match fs::symlink_metadata(&runtime) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(false),
        Err(error) => return Err(error),
    };
    // Never follow a junction or symlink into source files or user data.
    if !metadata.is_dir() || metadata.file_type().is_symlink() || runtime.canonicalize()? != runtime
    {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "The generated core-runtime must be a real directory within the Cargo profile",
        ));
    }
    fs::remove_dir_all(&runtime).map_err(|error| io::Error::new(error.kind(), format!("Unable to replace the generated CoreService runtime; close Studio processes using this build directory: {error}")))?;
    Ok(true)
}
