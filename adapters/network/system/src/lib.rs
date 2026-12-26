//! Read the current user's manual proxy settings without resolving a URL.
#![deny(unsafe_code)]

use std::fmt;

/// Private routing information. Keep both fields out of diagnostics.
pub struct ManualProxy {
    pub server: String,
    pub bypass: String,
}

/// The settings could not be safely represented as a manual configuration.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Unavailable;

impl fmt::Display for Unavailable {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("System proxy settings are unavailable.")
    }
}

impl std::error::Error for Unavailable {}

/// Read manual settings only. Never initiate automatic discovery or load a PAC script.
pub fn current_user() -> Result<Option<ManualProxy>, Unavailable> {
    #[cfg(windows)]
    return windows::read();
    #[cfg(not(windows))]
    Ok(None)
}

#[cfg(any(windows, test))]
fn manual(
    server: &[u16],
    bypass: &[u16],
    has_script: bool,
) -> Result<Option<ManualProxy>, Unavailable> {
    if server.is_empty() {
        return if has_script {
            Err(Unavailable)
        } else {
            Ok(None)
        };
    }
    // Reject userinfo, escapes, query strings, fragments and control characters
    // before passing any part of a potentially multi-protocol list to the caller.
    let field = |raw: &[u16]| {
        let text = String::from_utf16(raw).map_err(|_| Unavailable)?;
        if text.contains(['@', '%', '?', '#', '\\']) || text.chars().any(char::is_control) {
            return Err(Unavailable);
        }
        Ok(text)
    };
    let server = field(server)?;
    if server.trim().is_empty() {
        return Err(Unavailable);
    }
    Ok(Some(ManualProxy {
        server,
        bypass: field(bypass)?,
    }))
}

#[cfg(windows)]
#[allow(unsafe_code)]
mod windows {
    use super::{ManualProxy, Unavailable, manual};
    #[cfg(not(test))]
    use windows_sys::Win32::Networking::WinHttp::WinHttpGetIEProxyConfigForCurrentUser as query;
    use windows_sys::Win32::{
        Foundation::{ERROR_FILE_NOT_FOUND, GetLastError, GlobalFree},
        Networking::WinHttp::WINHTTP_CURRENT_USER_IE_PROXY_CONFIG,
    };

    // Tests set a synthetic thread-local last error and never query the account.
    #[cfg(test)]
    unsafe fn query(_: *mut WINHTTP_CURRENT_USER_IE_PROXY_CONFIG) -> i32 {
        0
    }

    struct Config(WINHTTP_CURRENT_USER_IE_PROXY_CONFIG);

    impl Drop for Config {
        fn drop(&mut self) {
            for ptr in [
                self.0.lpszProxy,
                self.0.lpszProxyBypass,
                self.0.lpszAutoConfigUrl,
            ] {
                if !ptr.is_null() {
                    // SAFETY: WinHTTP transfers each non-null string to the caller.
                    // This private owner is never copied or exposed.
                    unsafe { GlobalFree(ptr.cast()) };
                }
            }
        }
    }

    pub(super) fn read() -> Result<Option<ManualProxy>, Unavailable> {
        let mut config = Config(WINHTTP_CURRENT_USER_IE_PROXY_CONFIG::default());
        // SAFETY: the output is initialized, writable and exclusively owned.
        if unsafe { query(&mut config.0) } == 0 {
            // SAFETY: capture the calling thread's error before cleanup. WinHTTP
            // uses this specific code when the user has no configured settings.
            if unsafe { GetLastError() } == ERROR_FILE_NOT_FOUND {
                return Ok(None);
            }
            return Err(Unavailable);
        }
        // SAFETY: after success these are null or NUL-terminated strings owned
        // by config for the whole call.
        unsafe { decode(&config.0) }
    }

    #[test]
    fn missing_account_settings_mean_no_proxy() {
        use windows_sys::Win32::Foundation::SetLastError;
        // SAFETY: only set the calling test thread's error code.
        unsafe { SetLastError(ERROR_FILE_NOT_FOUND) };
        assert!(matches!(super::current_user(), Ok(None)));
    }

    #[test]
    fn other_lookup_failures_remain_unavailable() {
        use windows_sys::Win32::Foundation::{
            ERROR_ACCESS_DENIED, ERROR_PATH_NOT_FOUND, SetLastError,
        };
        for code in [ERROR_ACCESS_DENIED, ERROR_PATH_NOT_FOUND, 0] {
            // SAFETY: only set the calling test thread's error code.
            unsafe { SetLastError(code) };
            assert!(super::current_user().is_err());
        }
    }

    // Every non-null field must remain NUL-terminated and readable for the call.
    unsafe fn decode(
        cfg: &WINHTTP_CURRENT_USER_IE_PROXY_CONFIG,
    ) -> Result<Option<ManualProxy>, Unavailable> {
        // SAFETY: the caller guarantees the fields are live. Only inspect the
        // first code unit of the script field, never copy or resolve its URL.
        unsafe {
            manual(
                field(&cfg.lpszProxy)?,
                field(&cfg.lpszProxyBypass)?,
                !cfg.lpszAutoConfigUrl.is_null() && *cfg.lpszAutoConfigUrl != 0,
            )
        }
    }

    // The pointer must be null or refer to a live NUL-terminated WinHTTP string.
    unsafe fn field(ptr: &*mut u16) -> Result<&[u16], Unavailable> {
        if ptr.is_null() {
            return Ok(&[]);
        }
        for len in 0..32_768 {
            // SAFETY: each previous unit was nonzero, so this one is readable.
            if unsafe { *ptr.add(len) } == 0 {
                // SAFETY: all preceding units were read under the same owner.
                return Ok(unsafe { std::slice::from_raw_parts(*ptr, len) });
            }
        }
        Err(Unavailable)
    }

    #[test]
    fn automatic_detection_does_not_override_a_manual_proxy() {
        let mut server = [0x61, 0];
        let config = WINHTTP_CURRENT_USER_IE_PROXY_CONFIG {
            fAutoDetect: 1,
            lpszProxy: server.as_mut_ptr(),
            ..Default::default()
        };
        // SAFETY: the only non-null field points into the live array above.
        let result = unsafe { decode(&config) };
        assert!(
            matches!(result, Ok(Some(settings)) if settings.server == "a" && settings.bypass.is_empty())
        );
    }

    #[test]
    fn oversized_fields_are_rejected_without_truncation() {
        let mut raw = vec![0x61; 32_768];
        raw.push(0);
        let ptr = raw.as_mut_ptr();
        // SAFETY: the array is NUL-terminated and remains live throughout.
        let result = unsafe { field(&ptr) };
        assert!(result.is_err());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn select(
        server: &str,
        bypass: &str,
        script: bool,
    ) -> Result<Option<ManualProxy>, Unavailable> {
        manual(
            &server.encode_utf16().collect::<Vec<_>>(),
            &bypass.encode_utf16().collect::<Vec<_>>(),
            script,
        )
    }

    #[test]
    fn manual_settings_take_precedence_over_a_script() {
        let server = "http=one.invalid:80;https=two.invalid:8080";
        let bypass = "<local>;*.internal.invalid";
        let Ok(Some(settings)) = select(server, bypass, true) else {
            panic!("manual settings missing");
        };
        assert!(settings.server == server && settings.bypass == bypass);
    }

    #[test]
    fn explicit_script_without_manual_settings_is_unavailable() {
        assert!(select("", "", true).is_err());
    }

    #[test]
    fn no_manual_proxy_or_script_needs_no_discovery() {
        assert!(matches!(select("", "<local>", false), Ok(None)));
    }

    #[test]
    fn sensitive_fields_never_leave_the_boundary() {
        let server = "one.invalid";
        for value in [
            "http=one.invalid;https=http://user:example@two.invalid",
            "user%40one.invalid",
            "one.invalid?example",
            "one.invalid#example",
            "one.invalid\r\n",
        ] {
            assert!(select(value, "", false).is_err());
            assert!(select(server, value, false).is_err());
        }
    }

    #[test]
    fn invalid_utf16_cannot_change_routing_by_lossy_decoding() {
        assert!(manual(&[0xd800], &[], false).is_err());
        assert!(manual(&[0x61], &[0xdc00], false).is_err());
    }
}
