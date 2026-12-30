import { BrowserWindow, dialog } from "electron";
import type { OpenDialogOptions } from "electron";
import { z } from "zod";
import {
  FolderPreview,
  Id,
  KnowledgeCollection,
  KnowledgeCollectionInfo,
  KnowledgeDetails,
  KnowledgeDoc,
  KnowledgePaths,
  LibraryProgress,
  SavedDraft,
  SavedInput,
  SavedPatch,
  SavedResult,
  SearchModel,
  SecurityLevel,
  SecurityLevels,
} from "@aios/bridge-contract";
import type { Handler } from "./index.js";

const doc = (id: unknown) => `/knowledge/${encodeURIComponent(Id.parse(id))}`;
const saved = (id: unknown) => `/knowledge/saved/${encodeURIComponent(Id.parse(id))}`;

async function open(options: OpenDialogOptions): Promise<string[] | null> {
  const win = BrowserWindow.getFocusedWindow() ?? BrowserWindow.getAllWindows()[0];
  const result = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options);
  return result.canceled || !result.filePaths.length ? null : result.filePaths;
}

/** My secure knowledge. Files are only read by the backend; nothing here opens their content. */
export const knowledgeHandlers: Record<string, Handler> = {
  "knowledge.list": async (b) => z.array(KnowledgeDoc).parse(await b.client.request("GET", "/knowledge")),
  "knowledge.chooseFiles": async () =>
    open({
      title: "Add files to your secure knowledge",
      properties: ["openFile", "multiSelections"],
      filters: [
        // Every kind is shown: AIOS reads what it can and says why for the rest (an old .doc, a picture, a zip).
        {
          name: "Documents",
          extensions: ["pdf", "docx", "doc", "rtf", "xlsx", "xls", "csv", "pptx", "ppt", "txt", "md", "html", "htm"],
        },
        { name: "All files", extensions: ["*"] },
      ],
    }),
  "knowledge.chooseFolder": async () =>
    (await open({ title: "Choose a folder for your secure knowledge", properties: ["openDirectory"] }))?.[0] ?? null,
  "knowledge.addFiles": async (b, paths, collection) =>
    z.array(KnowledgeDoc).parse(
      await b.client.request("POST", "/knowledge", {
        paths: KnowledgePaths.parse(paths),
        collection: KnowledgeCollection.parse(collection),
      }),
    ),
  "knowledge.previewFolder": async (b, folder) =>
    FolderPreview.parse(
      await b.client.request("POST", "/knowledge/folder/preview", { path: z.string().min(1).max(1024).parse(folder) }),
    ),
  "knowledge.addFolder": async (b, folder) =>
    z
      .array(KnowledgeDoc)
      .parse(await b.client.request("POST", "/knowledge/folder", { path: z.string().min(1).max(1024).parse(folder) })),
  "knowledge.retry": async (b, id) => KnowledgeDoc.parse(await b.client.request("POST", `${doc(id)}/retry`)),
  "knowledge.remove": async (b, id) => {
    await b.client.request("DELETE", doc(id));
  },
  "knowledge.progress": async (b) => LibraryProgress.parse(await b.client.request("GET", "/knowledge/progress")),
  "knowledge.searchModel": async (b) => SearchModel.parse(await b.client.request("GET", "/knowledge/search-model")),
  "knowledge.downloadSearchModel": async (b) =>
    SearchModel.parse(await b.client.request("POST", "/knowledge/search-model/download")),
  "knowledge.collections": async (b) =>
    z.array(KnowledgeCollectionInfo).parse(await b.client.request("GET", "/knowledge/collections")),
  "knowledge.setAutoUse": async (b, name, autoUse) =>
    z.array(KnowledgeCollectionInfo).parse(
      await b.client.request("PUT", "/knowledge/collections/auto", {
        name: z.string().min(1).max(260).parse(name),
        auto_use: z.boolean().parse(autoUse),
      }),
    ),
  // Document masking: each document's private details, and whether it is held back.
  "knowledge.privateDetails": async (b, id) =>
    KnowledgeDetails.parse(await b.client.request("GET", `${doc(id)}/private`)),
  "knowledge.correctDetail": async (b, id, value, hidden) =>
    KnowledgeDetails.parse(
      await b.client.request("PUT", `${doc(id)}/private`, {
        value: z.string().min(1).max(2000).parse(value),
        hidden: z.boolean().nullable().parse(hidden),
      }),
    ),
  "knowledge.setLinkedDocument": async (b, id, change) =>
    KnowledgeDoc.parse(
      await b.client.request(
        "PUT",
        `${doc(id)}/linked`,
        z.object({ released: z.boolean().optional(), kept: z.boolean().optional() }).strict().parse(change),
      ),
    ),
  // Security levels (v1.0): raising takes effect at once; a lowering is refused by the backend
  // without the confirmation the window sets after it asked (R12).
  "knowledge.levels": async (b) => SecurityLevels.parse(await b.client.request("GET", "/knowledge/levels")),
  "knowledge.setCollectionLevel": async (b, name, level, confirmed, removeOwn) =>
    z.array(KnowledgeCollectionInfo).parse(
      await b.client.request("PUT", "/knowledge/collections/level", {
        name: z.string().min(1).max(260).parse(name),
        level: SecurityLevel.parse(level),
        confirmed: z.boolean().optional().parse(confirmed) ?? false,
        remove_own: z.array(Id).optional().parse(removeOwn) ?? [],
      }),
    ),
  "knowledge.setDocLevel": async (b, id, level, confirmed) =>
    KnowledgeDoc.parse(
      await b.client.request("PUT", `/knowledge/documents/${encodeURIComponent(Id.parse(id))}/level`, {
        level: SecurityLevel.nullable().parse(level),
        confirmed: z.boolean().optional().parse(confirmed) ?? false,
      }),
    ),
  // Save to my knowledge (v1.1). The summary is written by the local AI in the backend (R13).
  // It waits as long as the AI works: found in the T25 test, a conversation of 200 messages
  // took about six minutes, past the 300 seconds `fetch` waits for an answer to start.
  "knowledge.savedDraft": async (b, conversationId, messageId) =>
    SavedDraft.parse(
      await b.client.requestLong("POST", "/knowledge/saved/draft", {
        conversation_id: Id.parse(conversationId),
        message_id: messageId === undefined || messageId === null ? null : Id.parse(messageId),
      }),
    ),
  "knowledge.save": async (b, input) =>
    SavedResult.parse(await b.client.request("POST", "/knowledge/saved", SavedInput.parse(input))),
  "knowledge.saved": async (b, id) => SavedResult.parse(await b.client.request("GET", saved(id))),
  "knowledge.editSaved": async (b, id, patch) =>
    SavedResult.parse(await b.client.request("PATCH", saved(id), SavedPatch.parse(patch))),
  "knowledge.savedLinks": async (b, id) =>
    z.object({ saved_results: z.number().int() }).parse(await b.client.request("GET", `${doc(id)}/saved-links`))
      .saved_results,
};
