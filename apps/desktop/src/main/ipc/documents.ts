import { BrowserWindow, app, dialog, session, shell, type SaveDialogOptions } from "electron";
import path from "node:path";
import { z } from "zod";
import {
  DocumentContent,
  DocumentEstimate,
  DocumentFileType,
  DocumentIntent,
  DocumentKind,
  DocumentPlanInput,
  DocumentPlanResult,
  DocumentPlanUpdate,
  DocumentProgress,
  DocumentRun,
  DocumentSaveInput,
  DocumentSaveTarget,
  DocumentSaved,
  Id,
  WrittenDocument,
} from "@aios/bridge-contract";
import type { BackendHandle } from "../backend/spawn.js";
import type { Handler } from "./index.js";

/** Documents as output v1.0. The backend builds every file (D1); main shows the system save
 * window (B14) and, for a PDF, prints the view the window drew in a hidden window with scripts off
 * and no network (B5). The window never passes a path: only the save window gives one (R7). */

const doc = (id: unknown) => `/documents/${encodeURIComponent(Id.parse(id))}`;
const conv = (id: unknown) => `/conversations/${encodeURIComponent(Id.parse(id))}`;
const Text = z.string().min(1).max(200_000);
const SendOnce = z.array(z.string().max(512)).max(200).optional();

/** The names the save window shows for each type. */
const TYPE_NAMES: Record<DocumentFileType, string> = {
  docx: "Word document",
  pdf: "PDF",
  xlsx: "Excel workbook, the tables only",
  pptx: "PowerPoint presentation",
};

/** Copies saved in this session: Show in folder opens only these (F9). */
const saved = new Set<string>();

const parent = () => BrowserWindow.getFocusedWindow() ?? BrowserWindow.getAllWindows()[0];

/** The system save window, in Documents, with the name and the types offered; the type picked
 * first is listed first. Null when cancelled. */
async function chooseTarget(
  fileName: string,
  types: DocumentFileType[],
  first: DocumentFileType,
): Promise<{ path: string; type: DocumentFileType } | null> {
  const ordered = [first, ...types.filter((t) => t !== first)];
  const options: SaveDialogOptions = {
    title: "Save As",
    defaultPath: path.join(app.getPath("documents"), `${path.basename(fileName)}.${first}`),
    filters: ordered.map((t) => ({ name: TYPE_NAMES[t], extensions: [t] })),
  };
  const win = parent();
  const result = win ? await dialog.showSaveDialog(win, options) : await dialog.showSaveDialog(options);
  if (result.canceled || !result.filePath) return null;
  const extension = path.extname(result.filePath).slice(1).toLowerCase();
  const type = (ordered as string[]).includes(extension) ? (extension as DocumentFileType) : first;
  return { path: extension === type ? result.filePath : `${result.filePath}.${type}`, type };
}

/** The printed view (B5, D8): the window's own HTML, loaded in a hidden window of its own with
 * scripts off, every request refused but the page itself, then printed to A4. */
async function printToPdf(html: string): Promise<string> {
  const partition = "aios-print";
  const printing = session.fromPartition(partition, { cache: false });
  printing.setSpellCheckerEnabled(false); // no dictionary download (C-01)
  printing.setSpellCheckerLanguages([]);
  printing.webRequest.onBeforeRequest((details, cb) => cb({ cancel: !details.url.startsWith("data:") }));
  const win = new BrowserWindow({
    show: false,
    width: 794,
    height: 1123,
    webPreferences: { javascript: false, sandbox: true, partition, images: true, webgl: false, spellcheck: false },
  });
  try {
    await win.loadURL(`data:text/html;charset=utf-8;base64,${Buffer.from(html, "utf8").toString("base64")}`);
    // The template (D9): A4, the page number at the foot, in the same grey as the view.
    const pdf = await win.webContents.printToPDF({
      pageSize: "A4",
      printBackground: true,
      margins: { top: 0.79, bottom: 0.79, left: 0.87, right: 0.87 },
      displayHeaderFooter: true,
      headerTemplate: "<span></span>",
      footerTemplate:
        '<div style="width:100%;text-align:center;font-family:Arial,sans-serif;font-size:8pt;color:#8a6d3b"><span class="pageNumber"></span></div>',
    });
    return pdf.toString("base64");
  } finally {
    win.destroy();
  }
}

/** Write or change: the backend streams events (F5); the window follows progress by polling, and
 * this waits for the last event. Read to the end with no time limit: a section on a slow computer
 * can take minutes. */
async function run(b: BackendHandle, target: string, body: unknown): Promise<DocumentRun> {
  const text = await b.client.requestText("POST", target, body);
  let last: DocumentRun = { status: "failed", error: "document_interrupted", version: null };
  let error: string | null = null;
  for (const frame of text.split("\n\n")) {
    const event = /^event: (.+)$/m.exec(frame)?.[1];
    const data = /^data: (.+)$/m.exec(frame)?.[1];
    if (!event || !data) continue;
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(data) as Record<string, unknown>;
    } catch {
      continue;
    }
    if (event === "error" && typeof parsed.error === "string") error = parsed.error;
    if (event === "done" || event === "stopped") {
      const version = typeof parsed.version === "number" ? parsed.version : null;
      last = { status: event === "done" ? "done" : "stopped", error, version };
    }
  }
  if (last.status === "failed" && error) last = { ...last, error };
  return DocumentRun.parse(last);
}

async function save(
  b: BackendHandle,
  targetUrl: string,
  saveUrl: string,
  raw: unknown,
): Promise<DocumentSaved | null> {
  const input = DocumentSaveInput.parse(raw);
  const target = DocumentSaveTarget.parse(await b.client.request("GET", targetUrl));
  if (!target.file_types.includes(input.file_type)) throw new Error("unsupported_type");
  // A Sensitive project (C19), and material at CONFIDENTIAL or above (Security levels F12, B11).
  if ((target.restricted || target.asks_first) && !input.confirmed) throw new Error("confirmation_required");
  const chosen = await chooseTarget(target.file_name, target.file_types, input.file_type);
  if (!chosen) return null;
  if (chosen.type === "pdf" && !input.html) throw new Error("pdf_required");
  const body = {
    path: chosen.path,
    file_type: chosen.type,
    confirmed: input.confirmed ?? false,
    ...(input.version ? { version: input.version } : {}),
    ...(chosen.type === "docx" && input.chart_pictures?.length ? { chart_pictures: input.chart_pictures } : {}),
    ...(chosen.type === "pdf" && input.html ? { pdf: await printToPdf(input.html) } : {}),
  };
  const result = DocumentSaved.parse(await b.client.request("POST", saveUrl, body));
  saved.add(result.path);
  return result;
}

export const documentHandlers: Record<string, Handler> = {
  "documents.list": async (b, conversationId) =>
    z.array(WrittenDocument).parse(await b.client.request("GET", `${conv(conversationId)}/documents`)),
  "documents.forProject": async (b, projectId) =>
    z
      .array(WrittenDocument)
      .parse(await b.client.request("GET", `/projects/${encodeURIComponent(Id.parse(projectId))}/documents`)),
  "documents.get": async (b, id) => WrittenDocument.parse(await b.client.request("GET", doc(id))),
  "documents.content": async (b, id, version) => {
    const n = z.number().int().positive().optional().parse(version);
    return DocumentContent.parse(await b.client.request("GET", `${doc(id)}/content${n ? `?version=${n}` : ""}`));
  },
  "documents.progress": async (b, id) => DocumentProgress.parse(await b.client.request("GET", `${doc(id)}/progress`)),
  "documents.intent": async (b, conversationId, text) =>
    DocumentIntent.parse(
      await b.client.request("POST", `${conv(conversationId)}/documents/intent`, { text: Text.parse(text) }),
    ),
  "documents.plan": async (b, conversationId, input) =>
    DocumentPlanResult.parse(
      await b.client.requestLong("POST", `${conv(conversationId)}/documents/plan`, DocumentPlanInput.parse(input)),
    ),
  "documents.estimate": async (b, conversationId, kind, sections) =>
    DocumentEstimate.parse(
      await b.client.request("POST", `${conv(conversationId)}/documents/estimate`, {
        kind: DocumentKind.parse(kind),
        ...(sections === undefined ? {} : { sections: z.number().int().min(1).max(40).parse(sections) }),
      }),
    ),
  "documents.updatePlan": async (b, id, plan) => {
    await b.client.request("PUT", `${doc(id)}/plan`, DocumentPlanUpdate.parse(plan));
  },
  "documents.write": async (b, id, allowed, sendOnce) =>
    run(b, `${doc(id)}/write`, { allowed: z.boolean().optional().parse(allowed) ?? false, send_once: SendOnce.parse(sendOnce) }),
  "documents.change": async (b, id, text, allowed, sendOnce) =>
    run(b, `${doc(id)}/change`, {
      text: Text.parse(text),
      allowed: z.boolean().optional().parse(allowed) ?? false,
      send_once: SendOnce.parse(sendOnce),
    }),
  "documents.stop": async (b, id) => {
    await b.client.request("POST", `${doc(id)}/stop`);
  },
  "documents.remove": async (b, id) => {
    await b.client.request("DELETE", doc(id));
  },
  "documents.saveTarget": async (b, id) => DocumentSaveTarget.parse(await b.client.request("GET", `${doc(id)}/save-target`)),
  "documents.answerSaveTarget": async (b, messageId) =>
    DocumentSaveTarget.parse(
      await b.client.request("GET", `/messages/${encodeURIComponent(Id.parse(messageId))}/save-target`),
    ),
  "documents.saveCopy": async (b, id, input) => save(b, `${doc(id)}/save-target`, `${doc(id)}/save`, input),
  "documents.saveAnswer": async (b, messageId, input) => {
    const message = `/messages/${encodeURIComponent(Id.parse(messageId))}`;
    return save(b, `${message}/save-target`, `${message}/save`, input);
  },
  "documents.showInFolder": async (_b, target) => {
    const where = z.string().min(1).max(1024).parse(target);
    if (!saved.has(where)) throw new Error("not_saved_here");
    shell.showItemInFolder(where);
  },
};
