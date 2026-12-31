import { ipcMain } from "electron";
import { Channels } from "@aios/bridge-contract";
import type { BackendHandle } from "../backend/spawn.js";
import { chatHandlers, evidenceHandlers, searchHandlers } from "./chat.js";
import { attachmentHandlers } from "./attachments.js";
import { devicesHandlers } from "./devices.js";
import { documentHandlers } from "./documents.js";
import { knowledgeHandlers } from "./knowledge.js";
import { mediaHandlers } from "./media.js";
import { modelsHandlers } from "./models.js";
import { networkSecurityHandlers } from "./networkSecurity.js";
import { projectsHandlers, workspacesHandlers } from "./projects.js";
import { resourcesHandlers } from "./resources.js";
import { settingsHandlers } from "./settings.js";
import { setupHandlers } from "./setup.js";
import { skillsHandlers } from "./skills.js";
import { systemHandlers } from "./system.js";
import { voiceHandlers } from "./voice.js";

export type Handler = (backend: BackendHandle, ...args: unknown[]) => Promise<unknown>;

/** Every method the renderer may call. Unknown names are rejected. */
export const handlers: Record<string, Handler> = {
  ...systemHandlers,
  ...setupHandlers,
  ...settingsHandlers,
  ...workspacesHandlers,
  ...projectsHandlers,
  ...chatHandlers,
  ...searchHandlers,
  ...evidenceHandlers,
  ...attachmentHandlers,
  ...documentHandlers,
  ...knowledgeHandlers,
  ...skillsHandlers,
  ...networkSecurityHandlers,
  ...devicesHandlers,
  ...resourcesHandlers,
  ...modelsHandlers,
  ...voiceHandlers,
  ...mediaHandlers,
};

/** One registry of allowed calls. */
export function registerIpc(backend: BackendHandle): void {
  ipcMain.removeHandler(Channels.invoke); // a retried start registers again with the new backend
  ipcMain.handle(Channels.invoke, async (_event, method: unknown, ...args: unknown[]) => {
    if (typeof method !== "string" || !Object.hasOwn(handlers, method)) throw new Error("unknown_method");
    return handlers[method]!(backend, ...args);
  });
}
