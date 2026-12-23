// Build targets for the Node side of the build (ADR 0023): the same file and rules as
// build/targets.py. A target is an OS plus an architecture, e.g. "win-x64".
import { readFileSync } from "node:fs";

const FILE = new URL("./targets.json", import.meta.url);

/** Every target, by id. Keys starting with "$" or "_" are metadata. */
export function load() {
  const raw = JSON.parse(readFileSync(FILE, "utf8"));
  return Object.fromEntries(
    Object.entries(raw)
      .filter(([id]) => !id.startsWith("$") && !id.startsWith("_"))
      .map(([id, fields]) => [id, { id, ...fields }]),
  );
}

export function byId(id) {
  const all = load();
  if (!all[id]) throw new Error(`unknown target ${JSON.stringify(id)}; known: ${Object.keys(all).sort().join(", ")}`);
  return all[id];
}

/** The target for a Node platform and architecture (default: this machine), or null. */
export function findHost(nodePlatform = process.platform, arch = process.arch) {
  return Object.values(load()).find((t) => t.node === nodePlatform && t.arch === arch) ?? null;
}

/** AIOS_TARGET if set, otherwise this machine's target. */
export function selectedTarget(env = process.env) {
  if (env.AIOS_TARGET) return byId(env.AIOS_TARGET);
  const host = findHost();
  if (!host) throw new Error(`no build target for ${process.platform}-${process.arch}; set AIOS_TARGET`);
  return host;
}
