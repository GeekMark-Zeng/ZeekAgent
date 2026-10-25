import { desktopBridge } from "./channel-client";
import { desktopProtocolVersion } from "../../desktop/shared/bridge";
import { importState } from "../../desktop/shared/state-transfer";

export async function initializeDesktop() {
  const bridge = desktopBridge();
  if (!bridge) return;
  const result = await bridge.handshake();
  if (result.version !== desktopProtocolVersion || bridge.version !== desktopProtocolVersion)
    throw new Error("Desktop resources do not match. Rebuild or reinstall Studio.");
  if (result.state) importState(localStorage, result.state.entries, result.state.identity);
}
