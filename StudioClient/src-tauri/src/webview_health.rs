//! Observe renderer failures and reload only the UI, with a strict one-retry limit.

use std::cell::Cell;
use webview2_com::{
    Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_PROCESS_FAILED_KIND, COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED,
        COREWEBVIEW2_PROCESS_FAILED_REASON, ICoreWebView2ProcessFailedEventArgs2,
    },
    ProcessFailedEventHandler,
};
use windows_core::Interface;

#[derive(Default)]
struct RendererRecovery {
    attempted: Cell<bool>,
}

impl RendererRecovery {
    fn should_reload(&self, kind: COREWEBVIEW2_PROCESS_FAILED_KIND) -> bool {
        kind == COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED
            && !self.attempted.replace(true)
    }
}

pub fn install(window: &tauri::WebviewWindow) -> tauri::Result<()> {
    window.with_webview(|webview| {
        // This closure and the COM callback execute on the WebView's UI thread.
        let result = unsafe {
            webview.controller().CoreWebView2().and_then(|core| {
                let recovery = RendererRecovery::default();
                let handler = ProcessFailedEventHandler::create(Box::new(move |sender, args| {
                    let Some(args) = args else { return Ok(()) };
                    let mut kind = COREWEBVIEW2_PROCESS_FAILED_KIND::default();
                    args.ProcessFailedKind(&mut kind)?;
                    let mut reason = None;
                    let mut exit_code = None;
                    if let Ok(details) = args.cast::<ICoreWebView2ProcessFailedEventArgs2>() {
                        let mut value = COREWEBVIEW2_PROCESS_FAILED_REASON::default();
                        if details.Reason(&mut value).is_ok() {
                            reason = Some(value.0);
                        }
                        let mut value = 0;
                        if details.ExitCode(&mut value).is_ok() {
                            exit_code = Some(value);
                        }
                    }
                    crate::diagnostics::record(
                        "webview_process_failed",
                        serde_json::json!({
                            "kind": kind.0, "reason": reason, "exit_code": exit_code,
                        }),
                    );
                    if recovery.should_reload(kind) {
                        if let Some(core) = sender {
                            let result = core.Reload();
                            crate::diagnostics::record(
                                "webview_renderer_reload",
                                serde_json::json!({
                                    "automatic": true, "succeeded": result.is_ok(),
                                }),
                            );
                        }
                    }
                    Ok(())
                }));
                let mut token = 0;
                core.add_ProcessFailed(&handler, &mut token)
            })
        };
        if let Err(error) = result {
            crate::diagnostics::record(
                "webview_monitor_failed",
                serde_json::json!({
                    "error": error.to_string(),
                }),
            );
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED,
        COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_UNRESPONSIVE,
    };

    #[test]
    fn renderer_failure_reloads_once_without_consuming_retry_for_other_failures() {
        let recovery = RendererRecovery::default();
        assert!(!recovery.should_reload(COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED));
        assert!(
            !recovery.should_reload(COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_UNRESPONSIVE)
        );
        assert!(recovery.should_reload(COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED));
        assert!(!recovery.should_reload(COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED));
    }
}
