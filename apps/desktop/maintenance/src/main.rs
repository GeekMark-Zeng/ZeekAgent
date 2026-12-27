#![windows_subsystem = "windows"]
mod credentials;
mod profile;
mod reset;
#[cfg(test)]
mod tests;

use profile::{Profile, reject};
use std::{env, io, path::PathBuf, ptr};
use windows_sys::Win32::{
    Foundation::{CloseHandle, ERROR_INVALID_PARAMETER, GetLastError, WAIT_OBJECT_0},
    System::Threading::{OpenProcess, PROCESS_SYNCHRONIZE, WaitForSingleObject},
    UI::WindowsAndMessaging::*,
};

fn wait_for_exit(pid: u32) -> io::Result<()> {
    // SAFETY: request synchronization only, close the handle on either outcome.
    unsafe {
        let handle = OpenProcess(PROCESS_SYNCHRONIZE, 0, pid);
        if handle.is_null() {
            return if GetLastError() == ERROR_INVALID_PARAMETER {
                Ok(())
            } else {
                Err(reject("parent"))
            };
        }
        let result = WaitForSingleObject(handle, 30000);
        CloseHandle(handle);
        if result != WAIT_OBJECT_0 {
            return Err(reject("busy"));
        }
    }
    Ok(())
}

fn notify(title: &str, text: &str, style: u32) -> i32 {
    let wide = |s: &str| s.encode_utf16().chain([0]).collect::<Vec<_>>();
    // SAFETY: both buffers are valid for the duration of the synchronous call.
    unsafe {
        MessageBoxW(
            ptr::null_mut(),
            wide(text).as_ptr(),
            wide(title).as_ptr(),
            style | MB_SETFOREGROUND | MB_TOPMOST,
        )
    }
}

fn folder(name: &str) -> io::Result<PathBuf> {
    env::var_os(name)
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or_else(|| reject("location"))
}

fn review(dev: bool, pid: u32, text: &serde_json::Value) -> io::Result<bool> {
    wait_for_exit(pid)?;
    let isolated = env::var_os("STUDIO_PROFILE_DIR").is_some();
    let (home, config) = if isolated {
        let path = folder("STUDIO_PROFILE_DIR")?;
        (path.clone(), path)
    } else {
        (
            folder("LOCALAPPDATA")?.join("dev.zeekagent.studio"),
            folder("APPDATA")?.join("dev.zeekagent.studio"),
        )
    };
    let profile = Profile {
        home,
        config,
        dev,
        custom: isolated,
    };
    let plan = profile.inspect()?;
    let t = |key: &str| text[key].as_str().unwrap();
    let description = format!(
        "{}\n\n{}\n\n{}    {} / {} / {}\n{}    {}\n{}    {}\n{}",
        t("confirm"),
        t("body"),
        t("counts"),
        plan.workspaces,
        plan.sessions,
        plan.backups,
        t("home"),
        profile
            .home
            .join(if dev { "core-dev" } else { "core" })
            .display(),
        t("config"),
        if plan
            .targets
            .contains(&profile.config.join("connection.json"))
        {
            profile.config.join("connection.json").display().to_string()
        } else {
            t("shared").to_owned()
        },
        if isolated { t("custom") } else { "" }
    );
    // No silent flag, consent file, URL or IPC response can replace the local user's decision.
    if notify(
        t("title"),
        &description,
        MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2,
    ) != IDYES
    {
        return Ok(false);
    }
    let exe = env::current_exe()?;
    let helper = exe
        .with_file_name("core-runtime")
        .join("zeekagent-migrate.exe");
    reset::apply(&profile, &plan, &helper)?;
    Ok(true)
}

fn main() {
    let args = env::args().skip(1).collect::<Vec<_>>();
    let [flavor, lang, id] = args.as_slice() else {
        return;
    };
    let dev = match flavor.as_str() {
        "development" => true,
        "installed" => false,
        _ => return,
    };
    let Ok(pid) = id.parse::<u32>() else { return };
    if pid == 0 {
        return;
    }
    let messages: serde_json::Value = serde_json::from_str(include_str!("messages.json")).unwrap();
    let text = &messages[if lang == "zh-CN" { "zh" } else { "en" }];
    let (key, icon) = match review(dev, pid, text) {
        Ok(true) => ("ready", MB_ICONINFORMATION),
        Ok(false) => ("cancel", MB_ICONINFORMATION),
        Err(error) => {
            let key = match error.to_string().as_str() {
                "migration"
                | "migration receipt"
                | "unexpected migration"
                | "pair changed"
                | "unverified binding"
                | "migration review failed"
                | "programs still reserved" => "migration",
                "busy" | "workspace or active task" | "changed" | "unsafe" | "link" => "unsafe",
                "cleanup incomplete" | "vault cleanup" | "vault unavailable" => "partial",
                _ => "error",
            };
            (key, MB_ICONERROR)
        }
    };
    notify(
        text["title"].as_str().unwrap(),
        text[key].as_str().unwrap(),
        MB_OK | icon,
    );
}
