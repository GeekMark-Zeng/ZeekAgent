//! Minimal OS boundary for the offline maintenance command.
#![deny(unsafe_op_in_unsafe_fn)]

/// Verify the drive type before opening a possible mapped network location.
/// The caller separately rejects UNC paths, aliases, links and device names.
#[cfg(windows)]
pub fn fixed_drive(letter: u8) -> bool {
    use windows_sys::Win32::Storage::FileSystem::GetDriveTypeW;
    const FIXED: u32 = 3;
    if !letter.is_ascii_alphabetic() {
        return false;
    }
    let root = [letter as u16, b':' as u16, b'\\' as u16, 0];
    // SAFETY: root is a terminated local drive name kept alive for the call.
    unsafe { GetDriveTypeW(root.as_ptr()) == FIXED }
}
