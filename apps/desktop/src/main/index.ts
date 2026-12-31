import { app, BrowserWindow, dialog, Menu } from "electron";
import { startBackend, stopBackend } from "./backend/spawn.js";
import { registerIpc } from "./ipc/index.js";
import { currentPlatform, UNSUPPORTED_MESSAGE } from "./platform/index.js";
import { onSecondInstance, runStartup, startFailureText, superviseBackend } from "./startup.js";
import { createMainWindow, createStartupWindow } from "./window.js";
import { initUpdater } from "./updater.js";
import { configureLogFile, log } from "./logging.js";
import { disableBackgroundNetworking } from "./chromium.js";
import { isTestBuild, TEST_BUILD_NOTICE } from "./testBuild.js";
import { stopBackendBeforeQuit } from "./quit.js";

// Before anything else: no Chromium traffic of its own (C-01, AC-21).
disableBackgroundNetworking(app.commandLine);
// Electron's own folder, where the OS needs one apart from the AIOS data folder (before ready).
const userData = currentPlatform().userDataDir();
if (userData) app.setPath("userData", userData);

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
  // the code can be worked on, and so may a test build of a port where the platform allows them
  // (ADR 0024), which says so at every start.
  const testBuild = app.isPackaged && !currentPlatform().shipped;
  if (testBuild && !(currentPlatform().allowsTestBuilds && isTestBuild())) {
    dialog.showErrorBox("AIOS", UNSUPPORTED_MESSAGE);
    app.quit();
    return;
  }
  // Only after that check: a refused start leaves no folder behind (B14).
  const logs = currentPlatform().logsDir(app.isPackaged);
  if (logs) configureLogFile(logs);
  const menu = currentPlatform().applicationMenu();
  if (menu) Menu.setApplicationMenu(Menu.buildFromTemplate(menu));
  if (testBuild) {
    log("app.test_build", { component: "main" });
    await dialog.showMessageBox({ type: "warning", title: "AIOS", ...TEST_BUILD_NOTICE, buttons: ["OK"] });
  }
  const backend = await runStartup({
    showStarting: () => void showStarting(),
    startBackend: () => startBackend(),
    stopBackend,
    openApp: async (b) => {
      registerIpc(b);
      const main = await createMainWindow();
      started = true;
      const closeStartup = () => {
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

// Quitting from the menu (Cmd+Q on macOS) or through app.quit() does not close the windows
// first, so window-all-closed never runs: the backend is stopped here as well, and the app waits
// for it, so nothing the backend started outlives the app (no kill-on-close job on POSIX yet).
app.on(
  "will-quit",
  stopBackendBeforeQuit({
    stopBackend,
    markQuitting: () => {
      quitting = true;
    },
    quit: () => app.quit(),
  }),
);
