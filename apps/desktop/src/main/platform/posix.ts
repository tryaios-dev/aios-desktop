import type { ChildProcess } from "node:child_process";

/** How long the backend gets to stop on SIGTERM before its process group is killed. */
export const STOP_GRACE_MS = 5_000;

/** How often a stop checks whether the backend's process group is gone. */
const POLL_MS = 50;

function signal(group: number, sig: NodeJS.Signals | 0): boolean {
  try {
    process.kill(group, sig);
    return true;
  } catch {
    return false; // no process is left in the group
  }
}

/**
 * How macOS and the development fallback stop the backend (ADR 0023; Linux has its own way, linux.ts,
 * because the kernel already ends its children). The backend runs in its own process group (it is spawned
 * detached), so stopping it signals the whole group, including the Python interpreter the dev
 * launcher starts and the engines and evidence writer the backend started. SIGTERM first; the
 * promise settles once nothing in the group is left, and whatever is still there after the grace
 * period gets SIGKILL. The group is watched, not the backend alone: a child can outlive it.
 * Callers wait for it before the app exits, since there is no kill-on-close job on POSIX yet
 * (IPC-50, ADR 0023 D1).
 */
export async function stopProcessGroup(child: ChildProcess, graceMs = STOP_GRACE_MS): Promise<void> {
  if (child.pid === undefined) return;
  const group = -child.pid;
  if (!signal(group, "SIGTERM")) {
    // Not a group leader (started without detached), or the group is already gone.
    if (child.exitCode === null && child.signalCode === null) child.kill();
    return;
  }
  const deadline = Date.now() + graceMs;
  while (signal(group, 0)) {
    if (Date.now() >= deadline) {
      signal(group, "SIGKILL");
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
}
