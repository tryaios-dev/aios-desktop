/** What quitting needs from the app (Electron's `will-quit`). */
export interface QuitDeps {
  stopBackend(): Promise<void>;
  /** Tell crash recovery the app is closing, so it does not start the backend again. */
  markQuitting(): void;
  quit(): void;
  /** Run after Electron has finished handling the current event. */
  later?(fn: () => void): void;
}

/**
 * A `will-quit` handler that stops the backend (and every process it started) before the app
 * exits: the first `will-quit` is held back until the stop has settled, then the app quits again.
 *
 * The second quit must wait for the next turn of the event loop. A quit called while Electron is
 * still handling `will-quit` is ignored, and the app would never exit, which is what happens when
 * the stop settles at once (as it does on Windows).
 */
export function stopBackendBeforeQuit(d: QuitDeps): (event: { preventDefault(): void }) => void {
  let stopped = false;
  return (event) => {
    if (stopped) return;
    event.preventDefault();
    d.markQuitting();
    const quitLater = () => {
      stopped = true;
      (d.later ?? setImmediate)(() => d.quit());
    };
    // A stop that fails still quits: the backend also ends itself once the app is gone (IPC-51).
    d.stopBackend().then(quitLater, quitLater);
  };
}
