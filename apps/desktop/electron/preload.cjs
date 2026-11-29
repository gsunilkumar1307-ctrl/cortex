const { contextBridge, ipcRenderer } = require("electron");

// Secure, minimal Electron-to-Renderer bridge
// Renderer cannot access Node.js filesystem, shell, child_process, or raw IPC
contextBridge.exposeInMainWorld("cortexAPI", {
  showHud: (data) => ipcRenderer.send("hud-show", data),
  hideHud: () => ipcRenderer.send("hud-hide"),
  onWindowModeChanged: (callback) => {
    const listener = (event, mode) => callback(mode);
    ipcRenderer.on("window-mode-changed", listener);
    return () => ipcRenderer.removeListener("window-mode-changed", listener);
  },
  getWindowMode: () => ipcRenderer.invoke("get-window-mode"),
  setWindowMode: (mode) => ipcRenderer.send("set-window-mode", mode),
  setFloatingCompact: (isCompact) => ipcRenderer.send("set-floating-compact", isCompact),
  getFloatingCompact: () => ipcRenderer.invoke("get-floating-compact"),
  onFloatingCompactChanged: (callback) => {
    const listener = (event, compact) => callback(compact);
    ipcRenderer.on("floating-compact-changed", listener);
    return () => ipcRenderer.removeListener("floating-compact-changed", listener);
  },
  openExternal: (url) => ipcRenderer.invoke("open-external", url),
  copyToClipboard: (text) => ipcRenderer.invoke("copy-to-clipboard", text),
});
