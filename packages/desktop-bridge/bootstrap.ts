import { desktopBridge } from "./channel-client";
import { desktopProtocolVersion } from "../../contracts/ipc/bridge";
import { importState } from "../../contracts/ipc/state-transfer";

export async function initializeDesktop() {
  const bridge = desktopBridge();
  if (!bridge) return;
  const result = await bridge.handshake();
  if (result.version !== desktopProtocolVersion || bridge.version !== desktopProtocolVersion)
    throw new Error("Desktop resources do not match. Rebuild or reinstall Studio.");
  if (result.state) importState(localStorage, result.state.entries, result.state.identity);
}
