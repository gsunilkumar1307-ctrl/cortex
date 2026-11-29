import { app, BrowserWindow, ipcMain, globalShortcut, session, systemPreferences, screen, shell, clipboard } from "electron";
import path from "path";
import fs from "fs";
import { fileURLToPath } from "url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const preloadPath = path.join(__dirname, "preload.cjs");

let mainWin = null;
let hudWin = null;
let isFloatingMode = false;
let isCompactFloating = false;
let standardBounds = { width: 1120, height: 760, x: undefined, y: undefined };
let lastFloatingPosition = null;
let lastExpandedPosition = null;

function clampToBounds(targetBounds, displayBounds) {
  const width = Math.min(targetBounds.width, displayBounds.width);
  const height = Math.min(targetBounds.height, displayBounds.height);
  const maxX = displayBounds.x + displayBounds.width - width;
  const maxY = displayBounds.y + displayBounds.height - height;
  const clampedX = Math.max(displayBounds.x, Math.min(targetBounds.x ?? (maxX - 24), maxX));
  const clampedY = Math.max(displayBounds.y, Math.min(targetBounds.y ?? (displayBounds.y + 48), maxY));
  return { x: Math.round(clampedX), y: Math.round(clampedY), width: Math.round(width), height: Math.round(height) };
}

function getTargetDisplay() {
  try {
    const point = screen.getCursorScreenPoint();
    return screen.getDisplayNearestPoint(point) || screen.getPrimaryDisplay();
  } catch {
    return screen.getPrimaryDisplay();
  }
}

function getSessionSecret() {
  if (process.env.CORTEX_SESSION_SECRET) {
    return process.env.CORTEX_SESSION_SECRET.trim();
  }
  try {
    const rootDir = path.resolve(__dirname, "../../..");
    const secretFile = path.join(rootDir, ".session_secret");
    if (fs.existsSync(secretFile)) {
      return fs.readFileSync(secretFile, "utf-8").trim();
    }
  } catch (err) {
    console.warn("[electron] Could not read .session_secret:", err);
  }
  return "";
}

function setupPermissions() {
  if (process.platform === "darwin") {
    try {
      systemPreferences.askForMediaAccess("microphone").then((granted) => {
        console.log("[electron] Microphone access granted:", granted);
      });
    } catch (err) {
      console.warn("[electron] Could not request mic access:", err);
    }
  }

  if (session.defaultSession) {
    session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
      const allowed = ["media", "microphone", "camera", "notifications", "screen"];
      callback(allowed.includes(permission));
    });
    session.defaultSession.setPermissionCheckHandler((webContents, permission) => {
      return true;
    });
  }
}

function createMainWindow() {
  mainWin = new BrowserWindow({
    width: 1120,
    height: 760,
    minWidth: 400,
    minHeight: 520,
    title: "Cortex",
    backgroundColor: "#00000000",
    transparent: true,
    vibrancy: "under-window",
    visualEffectState: "active",
    titleBarStyle: "hiddenInset",
    trafficLightPosition: { x: 16, y: 16 },
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      preload: preloadPath,
    },
  });

  // Existing window creation logic unchanged
  mainWin.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://127.0.0.1:5173") || url.startsWith("http://localhost:5173")) {
      return { action: "allow" };
    }
    if (url.startsWith("https://") || url.startsWith("http://")) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  mainWin.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith("http://127.0.0.1:5173") && !url.startsWith("http://localhost:5173")) {
      event.preventDefault();
      if (url.startsWith("https://") || url.startsWith("http://")) {
        shell.openExternal(url);
      }
    }
  });

  mainWin.loadURL(process.env.CORTEX_DESKTOP_URL || "http://127.0.0.1:5173");

  // Track user-dragged position in floating mode
  mainWin.on("moved", () => {
    if (mainWin && isFloatingMode) {
      const bounds = mainWin.getBounds();
      lastFloatingPosition = { x: bounds.x, y: bounds.y, width: bounds.width, height: bounds.height };
    }
  });

  mainWin.on("close", () => {
    mainWin = null;
  });
}

function createHudWindow() {
  hudWin = new BrowserWindow({
    width: 440,
    height: 220,
    x: 20,
    y: 40,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    focusable: false,
    hasShadow: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      preload: preloadPath,
    },
  });

  hudWin.loadURL((process.env.CORTEX_DESKTOP_URL || "http://127.0.0.1:5173") + "#hud");
  hudWin.setIgnoreMouseEvents(true, { forward: true });
  hudWin.hide();
}

app.whenReady().then(() => {
  setupPermissions();

  const sessionSecret = getSessionSecret();
  if (sessionSecret && session.defaultSession) {
    const authorizedOrigin = (process.env.CORTEX_API_ORIGIN || "http://127.0.0.1:8765").replace(/\/+$/, "");
    const allowedFilter = [
      `${authorizedOrigin}/*`,
      "http://127.0.0.1:8765/*",
      "http://localhost:8765/*",
    ];
    session.defaultSession.webRequest.onBeforeSendHeaders(
      { urls: allowedFilter },
      (details, callback) => {
        try {
          const reqUrl = new URL(details.url);
          if (
            reqUrl.origin === authorizedOrigin ||
            reqUrl.origin === "http://127.0.0.1:8765" ||
            reqUrl.origin === "http://localhost:8765"
          ) {
            details.requestHeaders["X-Cortex-Session"] = sessionSecret;
          }
        } catch (err) {
          console.warn("[electron] Invalid request URL in onBeforeSendHeaders:", err);
        }
        callback({ requestHeaders: details.requestHeaders });
      }
    );
  }

  createMainWindow();
  createHudWindow();

  globalShortcut.register("CommandOrControl+K", () => {
    if (mainWin) {
      mainWin.webContents.send("toggle-palette");
      if (!mainWin.isFocused()) mainWin.focus();
    }
  });

  globalShortcut.register("Alt+Space", () => {
    if (mainWin) {
      if (mainWin.isVisible() && mainWin.isFocused()) {
        mainWin.hide();
      } else {
        if (isFloatingMode) {
          const targetDisplay = getTargetDisplay();
          const workArea = targetDisplay.workArea;
          const floatWidth = isCompactFloating ? 320 : 430;
          const floatHeight = isCompactFloating ? 72 : Math.min(720, workArea.height - 64);
          const targetBounds = lastFloatingPosition || {
            x: workArea.x + workArea.width - floatWidth - 24,
            y: workArea.y + 48,
            width: floatWidth,
            height: floatHeight,
          };
          const finalBounds = clampToBounds(targetBounds, workArea);
          mainWin.setBounds(finalBounds);
        }
        mainWin.show();
        mainWin.focus();
      }
    }
  });
});

// Helper to initialize floating mode (shared logic)
function initFloatingMode() {
  isFloatingMode = true;
  mainWin.setMinimumSize(320, 72);
  const targetDisplay = getTargetDisplay();
  const workArea = targetDisplay.workArea;
  const floatWidth = 430;
  const floatHeight = Math.min(720, workArea.height - 64);
  const targetBounds = lastFloatingPosition || {
    x: workArea.x + workArea.width - floatWidth - 24,
    y: workArea.y + 48,
    width: floatWidth,
    height: floatHeight,
  };
  const finalBounds = clampToBounds(targetBounds, workArea);
  if (process.platform === "darwin") {
    try {
      mainWin.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
      mainWin.setFullScreenable(false);
    } catch (e) {
      console.warn("[electron] Error configuring Spaces visibility:", e);
    }
  }
  mainWin.setAlwaysOnTop(true, "floating");
  mainWin.setBounds(finalBounds);
  lastFloatingPosition = { ...finalBounds };
}

// ─── Floating Assistant Mode Controls ──────────────────────────────────────────
ipcMain.on("set-window-mode", (event, mode) => {
  if (!mainWin) return;
  if (mode === "floating") {
    if (!isFloatingMode) {
      standardBounds = mainWin.getBounds();
    }
    initFloatingMode();
    mainWin.webContents.send("window-mode-changed", "floating");
  } else {
    isFloatingMode = false;
    mainWin.setMinimumSize(400, 520);
    if (process.platform === "darwin") {
      try {
        mainWin.setVisibleOnAllWorkspaces(false);
        mainWin.setFullScreenable(true);
      } catch (e) {
        console.warn("[electron] Error resetting Spaces visibility:", e);
      }
    }
    mainWin.setAlwaysOnTop(false);
    if (standardBounds && standardBounds.width && standardBounds.height) {
      const targetDisplay = getTargetDisplay();
      const workArea = targetDisplay.workArea;
      const finalStandard = clampToBounds(standardBounds, workArea);
      mainWin.setBounds(finalStandard);
    } else {
      mainWin.setSize(1120, 760);
      mainWin.center();
    }
    mainWin.webContents.send("window-mode-changed", "standard");
    // Notify renderer that compact mode is off when exiting standard
    mainWin.webContents.send("floating-compact-changed", false);
  }
});

ipcMain.handle("get-window-mode", () => {
  return isFloatingMode ? "floating" : "standard";
});

// ─── Compact Mini-Pill Controls (Phase 2.1) ──────────────────────────────────
ipcMain.on("set-floating-compact", (event, isCompact) => {
  if (!mainWin || !isFloatingMode) return;
  const compactBool = Boolean(isCompact);
  if (isCompactFloating === compactBool) return;

  const targetDisplay = getTargetDisplay();
  const workArea = targetDisplay.workArea;

  if (compactBool) {
    const currentBounds = mainWin.getBounds();
    lastExpandedPosition = { ...currentBounds };
    isCompactFloating = true;
    mainWin.setMinimumSize(320, 72);
    const pillWidth = 320;
    const pillHeight = 72;
    const targetX = currentBounds.x + currentBounds.width - pillWidth;
    const targetY = currentBounds.y;
    const clamped = clampToBounds({ x: targetX, y: targetY, width: pillWidth, height: pillHeight }, workArea);
    mainWin.setBounds(clamped);
    lastFloatingPosition = { ...clamped };
  } else {
    isCompactFloating = false;
    const floatWidth = 430;
    const floatHeight = Math.min(720, workArea.height - 64);
    let targetBounds = lastExpandedPosition || {
      x: workArea.x + workArea.width - floatWidth - 24,
      y: workArea.y + 48,
      width: floatWidth,
      height: floatHeight,
    };
    if (lastFloatingPosition) {
      targetBounds = {
        x: lastFloatingPosition.x + lastFloatingPosition.width - floatWidth,
        y: lastFloatingPosition.y,
        width: floatWidth,
        height: floatHeight,
      };
    }
    const clamped = clampToBounds(targetBounds, workArea);
    mainWin.setBounds(clamped);
    lastFloatingPosition = { ...clamped };
  }

  mainWin.webContents.send("floating-compact-changed", isCompactFloating);
});

ipcMain.handle("get-floating-compact", () => {
  return Boolean(isCompactFloating);
});

// Secure external browser navigation
ipcMain.handle("open-external", async (_, url) => {
  if (typeof url === "string" && (url.startsWith("https://") || url.startsWith("http://"))) {
    await shell.openExternal(url);
    return true;
  }
  return false;
});

// Secure system clipboard bridge
ipcMain.handle("copy-to-clipboard", async (_, text) => {
  if (typeof text !== "string") return false;
  try {
    clipboard.writeText(text);
    return true;
  } catch (err) {
    console.error("Failed to write to system clipboard in main process:", err);
    return false;
  }
});

// HUD IPC bridge
ipcMain.on("hud-show", (_, data) => {
  if (!hudWin) return;
  hudWin.webContents.send("hud-update", data);
  hudWin.show();
});

ipcMain.on("hud-hide", () => {
  if (hudWin) hudWin.hide();
});

app.on("window-all-closed", () => {
  globalShortcut.unregisterAll();
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createMainWindow();
    createHudWindow();
  }
});
