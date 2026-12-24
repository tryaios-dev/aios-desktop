import { app, BrowserWindow, dialog, Menu } from "electron";
import { startBackend, stopBackend } from "./backend/spawn.js";
import { registerIpc } from "./ipc/index.js";
import { currentPlatform, UNSUPPORTED_MESSAGE } from "./platform/index.js";
import { onSecondInstance, runStartup, startFailureText, superviseBackend } from "./startup.js";
import { createMainWindow, createStartupWindow } from "./window.js";
import { initUpdater } from "./updater.js";
import { configureLogFile, log } from "./logging.js";
import { disableBackgroundNetworking } from "./chromium.js";
import { menuTemplate } from "./menu.js";

// Before anything else: no Chromium traffic of its own (C-01, AC-21).
disableBackgroundNetworking(app.commandLine);

// A second launch only wakes the running copy (second-instance below) and exits. app.quit() is
// not immediate, so it must not reach the start-up below: that would flash "Starting AIOS…"
// and start a second backend.
const primary = app.requestSingleInstanceLock();
if (!primary) app.quit();

let startupWindow: BrowserWindow | undefined;
let started = false;
let quitting = false;

function showStarting(): BrowserWindow {
  if (!startupWindow || startupWindow.isDestroyed()) startupWindow = createStartupWindow();
  return startupWindow;
}

app.on("before-quit", () => {
  quitting = true;
});

app.on("second-instance", () => {
  if (!app.isReady()) return;
  onSecondInstance(BrowserWindow.getAllWindows(), () => void (started ? createMainWindow() : showStarting()));
});

app.whenReady().then(async () => {
  if (!primary) return;
  // The installed app runs only on an OS AIOS ships for. Development builds may run elsewhere so
  // the code can be worked on, but they are never shipped.
  if (app.isPackaged && !currentPlatform().shipped) {
    dialog.showErrorBox("AIOS", UNSUPPORTED_MESSAGE);
    app.quit();
    return;
  }
  // No default File/Edit/View menu (S8): before any window, so none ever shows it.
  const menu = menuTemplate(currentPlatform().menu);
  Menu.setApplicationMenu(menu ? Menu.buildFromTemplate(menu) : null);
  // Only after that check: a refused start leaves no folder behind (B14).
  const logs = currentPlatform().logsDir(app.isPackaged);
  if (logs) configureLogFile(logs);
  // Start-up phases in the log (Ready for testing M3): milliseconds only. Logged once the backend
  // is up: a start refused for the key store writes nothing (R3).
  const electronMs = Math.round(process.uptime() * 1000);
  let phaseStart = performance.now();
  const phase = (event: string) => {
    const now = performance.now();
    log(event, { durationMs: Math.round(now - phaseStart) });
    phaseStart = now;
  };
  const backend = await runStartup({
    showStarting: () => {
      phaseStart = performance.now(); // each try times from its own start, not from a dialog
      showStarting();
    },
    startBackend: async () => {
      const b = await startBackend();
      log("startup.electron", { durationMs: electronMs }); // launch to Electron ready
      phase("startup.backend"); // launch of the backend to its READY line
      return b;
    },
    stopBackend,
    openApp: async (b) => {
      registerIpc(b);
      const main = await createMainWindow();
      started = true;
      const closeStartup = () => {
        phase("startup.window"); // backend ready to the main window shown
        log("startup.shown", { durationMs: Math.round(process.uptime() * 1000) });
        startupWindow?.close();
        startupWindow = undefined;
      };
      if (main.isVisible()) closeStartup();
      else main.once("show", closeStartup);
    },
    askRetryOrQuit: async (code) => {
      const { detail, canRetry } = startFailureText(code, currentPlatform().keyStoreUnavailable);
      const { response } = await dialog.showMessageBox(showStarting(), {
        type: "error",
        title: "AIOS",
        message: "AIOS could not start",
        detail,
        buttons: canRetry ? ["Retry", "Quit"] : ["Quit"],
        defaultId: 0,
        cancelId: canRetry ? 1 : 0,
        noLink: true,
      });
      return canRetry && response === 0 ? "retry" : "quit";
    },
    quit: () => app.quit(),
    quitting: () => quitting,
  });
  if (!backend) return;
  let current = backend;
  // Respects the update check switch in Settings. Never on a platform without in-app updates (P6).
  if (currentPlatform().updates) initUpdater(() => current);
  log("app.ready", { port: backend.apiPort });
  // Crash recovery: a backend that stops while AIOS is open is started again.
  void superviseBackend(backend, {
    startBackend: () => startBackend(),
    stopBackend,
    replaced: (b) => {
      current = b;
      registerIpc(b);
      // The window reloads its data from the new backend (nothing it showed is lost).
      for (const win of BrowserWindow.getAllWindows()) win.webContents.reload();
    },
    askRestartOrQuit: async (code) => {
      const win = BrowserWindow.getAllWindows()[0];
      const options = {
        type: "error" as const,
        title: "AIOS",
        message: "AIOS stopped working",
        detail: `The background service stopped several times. Your projects and conversations are safe. Restart it, or quit and open AIOS again later.\n\nCode: ${code}`,
        buttons: ["Restart", "Quit"],
        defaultId: 0,
        cancelId: 1,
        noLink: true,
      };
      const { response } = win ? await dialog.showMessageBox(win, options) : await dialog.showMessageBox(options);
      return response === 0 ? "retry" : "quit";
    },
    quit: () => app.quit(),
    quitting: () => quitting,
  });
});

app.on("window-all-closed", async () => {
  quitting = true; // before the backend stops, so crash recovery does not start it again
  await stopBackend();
  app.quit();
});
