import { BrowserWindow, dialog } from "electron";
import { z } from "zod";
import { AddedChatFiles, ChatFile, Id, KnowledgeDoc } from "@aios/bridge-contract";
import type { Handler } from "./index.js";

const files = (conversationId: unknown) => `/conversations/${encodeURIComponent(Id.parse(conversationId))}/files`;
const one = (conversationId: unknown, fileId: unknown) =>
  `${files(conversationId)}/${encodeURIComponent(Id.parse(fileId))}`;

/** Paths the preload worked out for dropped or pasted files (B3). Never a path the window typed:
 * only the preload calls this, with what webUtils gives for each File. */
const Paths = z.array(z.string().min(1).max(1024)).min(1).max(50);
/** "Added one by one": where a file kept from a conversation goes in My secure knowledge (B13). */
const ONE_BY_ONE = "Added one by one";

async function chooseFiles(): Promise<string[] | null> {
  const win = BrowserWindow.getFocusedWindow() ?? BrowserWindow.getAllWindows()[0];
  const options = {
    title: "Add files to this conversation",
    properties: ["openFile", "multiSelections"] as Array<"openFile" | "multiSelections">,
  };
  const result = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
  return result.canceled || !result.filePaths.length ? null : result.filePaths;
}

/** Files in a conversation v1.0. The backend reads the files (R1); nothing here opens them. */
export const attachmentHandlers: Record<string, Handler> = {
  "attachments.list": async (b, conversationId) =>
    z.array(ChatFile).parse(await b.client.request("GET", files(conversationId))),
  // The + button's Add files: the picker runs here, in Electron main (B3).
  "attachments.pick": async (b, conversationId) => {
    const target = files(conversationId);
    const paths = await chooseFiles();
    if (!paths) return null;
    return AddedChatFiles.parse(await b.client.request("POST", target, { paths: Paths.parse(paths) }));
  },
  // A drop or a paste: the preload worked the paths out from the File objects (B3).
  "attachments.addPaths": async (b, conversationId, paths) =>
    AddedChatFiles.parse(await b.client.request("POST", files(conversationId), { paths: Paths.parse(paths) })),
  "attachments.remove": async (b, conversationId, fileId) => {
    await b.client.request("DELETE", one(conversationId, fileId));
  },
  // Also keep in My secure knowledge (F10, B13): the library's own add with the file's path, which
  // only Electron main sees. A file that has moved cannot be kept (C18).
  "attachments.keep": async (b, conversationId, fileId) => {
    const { path } = z
      .object({ path: z.string().min(1).max(1024) })
      .parse(await b.client.request("GET", `${one(conversationId, fileId)}/path`));
    const docs = z
      .array(KnowledgeDoc)
      .parse(await b.client.request("POST", "/knowledge", { paths: [path], collection: ONE_BY_ONE }));
    const doc = docs[0];
    if (!doc) throw new Error("file_not_kept");
    return ChatFile.parse(
      await b.client.request("PUT", `${one(conversationId, fileId)}/kept`, { doc_id: Id.parse(doc.id) }),
    );
  },
};
