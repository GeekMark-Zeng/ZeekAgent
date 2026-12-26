//! Enumerate a completed command's tmpfs. The host requests each chunk
//! individually, extending the control lease without trusting tool output.
use super::{invalid, receive, reply};
use std::{
    fs,
    io::{self, Read, Write},
    path::{Path, PathBuf},
    sync::mpsc::Receiver,
    time::Duration,
};

const FILE_LIMIT: u64 = 64 * 1024 * 1024;
const TREE_LIMIT: u64 = 256 * 1024 * 1024;
const MAX_ENTRIES: usize = 200_000;

fn hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        output.push(HEX[(byte >> 4) as usize] as char);
        output.push(HEX[(byte & 15) as usize] as char);
    }
    output
}

fn quiet() -> io::Result<()> {
    // Only the image guard and the container init may be running.
    #[cfg(all(target_os = "linux", not(test)))]
    for entry in fs::read_dir("/proc")? {
        if let Ok(pid) = entry?.file_name().to_string_lossy().parse::<u32>()
            && pid != 1
            && pid != std::process::id()
        {
            return Err(invalid());
        }
    }
    Ok(())
}

fn path(root: &Path, name: &Path) -> io::Result<String> {
    let relative = name.strip_prefix(root).map_err(|_| invalid())?;
    let mut parts = vec![];
    for component in relative {
        let text = component.to_str().ok_or_else(invalid)?;
        if text.contains(['\\', ':', '\0', '/'])
            || text.eq_ignore_ascii_case(".git")
            || text.eq_ignore_ascii_case(".zeek")
        {
            return Err(invalid());
        }
        parts.push(text);
    }
    let rendered = parts.join("/");
    if rendered.is_empty() || rendered.len() > 4096 {
        return Err(invalid());
    }
    Ok(hex(rendered.as_bytes()))
}

pub(super) fn send(
    input: &Receiver<String>,
    output: &mut impl Write,
    root: &Path,
    lease: Duration,
) -> io::Result<()> {
    quiet()?;
    let mut next = |line: String| -> io::Result<()> {
        reply(output, line.as_bytes())?;
        if receive(input, lease)? != "NEXT" {
            return Err(invalid());
        }
        Ok(())
    };
    let mut entries = 0usize;
    let mut total = 0u64;
    let mut dirs = vec![root.to_owned()];
    let mut bytes = [0u8; 30 * 1024];
    while let Some(dir) = dirs.pop() {
        let mut children = Vec::<PathBuf>::new();
        for item in fs::read_dir(&dir)? {
            if entries == MAX_ENTRIES {
                return Err(invalid());
            }
            entries += 1;
            children.push(item?.path());
        }
        children.sort_unstable();
        for name in children {
            let encoded = path(root, &name)?;
            let info = name.symlink_metadata()?;
            if info.is_dir() {
                next(format!("{{\"directory\":\"{encoded}\"}}\n"))?;
                dirs.push(name);
                continue;
            }
            if !info.is_file() || info.len() > FILE_LIMIT {
                return Err(invalid());
            }
            #[cfg(unix)]
            if std::os::unix::fs::MetadataExt::nlink(&info) != 1 {
                return Err(invalid());
            }
            total = total
                .checked_add(info.len())
                .filter(|n| *n <= TREE_LIMIT)
                .ok_or_else(invalid)?;
            let mut file = fs::File::open(&name)?;
            let mut left = info.len();
            next(format!("{{\"file\":\"{encoded}\",\"size\":{left}}}\n"))?;
            while left > 0 {
                let size = bytes.len().min(left as usize);
                file.read_exact(&mut bytes[..size])?;
                next(format!("{{\"bytes\":\"{}\"}}\n", hex(&bytes[..size])))?;
                left -= size as u64;
            }
            if file.read(&mut bytes[..1])? != 0 {
                return Err(invalid());
            }
        }
    }
    quiet()?;
    reply(output, b"{\"complete\":true}\n")
}
