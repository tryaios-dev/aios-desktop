/**
 * Preload: exposes window.aios and nothing else. No token, no Node, no raw ipcRenderer.
 * Every method name here must be registered in main/ipc/ (unknown names are rejected).
 */
import { contextBridge, ipcRenderer, webUtils } from "electron";
import type { AiosBridge } from "@aios/bridge-contract";

// The platform id, given by main as a launch argument (window.ts). Main chooses it; the sandboxed
// preload only passes it on. A literal here: the preload bundles nothing at run time.
const PLATFORM_ARG = "--aios-platform=";
const platformId = process.argv.find((a) => a.startsWith(PLATFORM_ARG))?.slice(PLATFORM_ARG.length);

// Results are validated with zod in main before they arrive here.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const invoke = (method: string, ...args: unknown[]): Promise<any> => ipcRenderer.invoke("aios:invoke", method, ...args);

const bridge: AiosBridge = {
  ...(platformId ? { platform: platformId } : {}),
  system: {
    health: () => invoke("system.health"),
    status: () => invoke("system.status"),
    info: () => invoke("system.info"),
    supportBundle: () => invoke("system.supportBundle"),
    openLink: (url) => invoke("system.openLink", url),
  },
  setup: {
    status: () => invoke("setup.status"),
    createStore: () => invoke("setup.createStore"),
    createProject: () => invoke("setup.createProject"),
    complete: () => invoke("setup.complete"),
    chooseBackupFolder: () => invoke("setup.chooseBackupFolder"),
    chooseBackupLocation: () => invoke("setup.chooseBackupLocation"),
    setBackupLocation: (folder) => invoke("setup.setBackupLocation", folder),
    backup: () => invoke("setup.backup"),
    newRecoveryKey: () => invoke("setup.newRecoveryKey"),
    saveRecoveryKey: (recoveryKey) => invoke("setup.saveRecoveryKey", recoveryKey),
    restore: (input) => invoke("setup.restore", input),
  },
  settings: {
    get: () => invoke("settings.get"),
    update: (patch) => invoke("settings.update", patch),
    network: () => invoke("settings.network"),
    checkForUpdates: () => invoke("settings.checkForUpdates"),
    installUpdate: () => invoke("settings.installUpdate"),
    updateOutcome: () => invoke("settings.updateOutcome"),
    checkCatalogue: () => invoke("settings.checkCatalogue"),
    masking: () => invoke("settings.masking"),
    updateMasking: (categories) => invoke("settings.updateMasking", categories),
    namesModel: () => invoke("settings.namesModel"),
    downloadNamesModel: () => invoke("settings.downloadNamesModel"),
    maskingTerms: (workspaceId) => invoke("settings.maskingTerms", workspaceId),
    addMaskingTerm: (workspaceId, term, kind) => invoke("settings.addMaskingTerm", workspaceId, term, kind),
    removeMaskingTerm: (workspaceId, termId) => invoke("settings.removeMaskingTerm", workspaceId, termId),
  },
  workspaces: {
    list: () => invoke("workspaces.list"),
    create: (input) => invoke("workspaces.create", input),
    rename: (id, patch) => invoke("workspaces.rename", id, patch),
  },
  projects: {
    list: (workspaceId) => invoke("projects.list", workspaceId),
    create: (input) => invoke("projects.create", input),
    update: (id, patch) => invoke("projects.update", id, patch),
    remove: (id) => invoke("projects.remove", id),
    reclassify: (id, to) => invoke("projects.reclassify", id, to),
    setCompanyAi: (id, enabled, confirmed) => invoke("projects.setCompanyAi", id, enabled, confirmed),
    exportPackage: (id, input) => invoke("projects.exportPackage", id, input),
    choosePackage: () => invoke("projects.choosePackage"),
    importPackage: (path, workspaceId) => invoke("projects.importPackage", path, workspaceId),
  },
  conversations: {
    list: (projectId) => invoke("conversations.list", projectId),
    create: (projectId, title) => invoke("conversations.create", projectId, title),
    update: (id, patch) => invoke("conversations.update", id, patch),
    remove: (id) => invoke("conversations.remove", id),
    setProvider: (id, to, confirmed, resourceId, modelId) =>
      invoke("conversations.setProvider", id, to, confirmed, resourceId, modelId),
    messages: (id) => invoke("conversations.messages", id),
    send: (id, ...rest) => invoke("conversations.send", id, ...rest),
    searchSuggest: (id, input) => invoke("conversations.searchSuggest", id, input),
    searchRun: (id, searchId, words) => invoke("conversations.searchRun", id, searchId, words),
    regenerate: (id, allowed, knowledgeIds, sendOnce, mode, searchId, preparedId) =>
      invoke("conversations.regenerate", id, allowed, knowledgeIds, sendOnce, mode, searchId, preparedId),
    startCheck: (id, messageId) => invoke("conversations.startCheck", id, messageId),
    checks: (id) => invoke("conversations.checks", id),
    stopCheck: (id, checkId) => invoke("conversations.stopCheck", id, checkId),
    addAnswer: (id, messageId, added) => invoke("conversations.addAnswer", id, messageId, added),
    continueLocally: (id, input) => invoke("conversations.continueLocally", id, input),
    maskingPreview: (id, input) => invoke("conversations.maskingPreview", id, input),
    maskingChoice: (id, value, choice) => invoke("conversations.maskingChoice", id, value, choice),
    maskingCopy: (id, copy, hide) => invoke("conversations.maskingCopy", id, copy, hide),
    maskingRecord: (id, messageId) => invoke("conversations.maskingRecord", id, messageId),
    generation: (id) => invoke("conversations.generation", id),
    stop: (id) => invoke("conversations.stop", id),
    summary: (id) => invoke("conversations.summary", id),
    providers: () => invoke("conversations.providers"),
  },
  search: {
    query: (q, workspaceId) => invoke("search.query", q, workspaceId),
  },
  resources: {
    list: () => invoke("resources.list"),
    link: (id, monthlyLimit, language) => invoke("resources.link", id, monthlyLimit, language),
    unlink: (id) => invoke("resources.unlink", id),
    setLimit: (id, monthlyLimit) => invoke("resources.setLimit", id, monthlyLimit),
    setLanguage: (id, language) => invoke("resources.setLanguage", id, language),
    searchServices: () => invoke("resources.searchServices"),
    prices: () => invoke("resources.prices"),
    checkPrices: () => invoke("resources.checkPrices"),
    openPage: (url) => invoke("resources.openPage", url),
  },
  networkSecurity: {
    state: () => invoke("networkSecurity.state"),
    check: (findingId) => invoke("networkSecurity.check", findingId),
    seen: () => invoke("networkSecurity.seen"),
    explain: (findingId) => invoke("networkSecurity.explain", findingId),
    deleteFindings: () => invoke("networkSecurity.deleteFindings"),
    setAdmin: (on) => invoke("networkSecurity.setAdmin", on),
    history: () => invoke("networkSecurity.history"),
  },
  skills: {
    list: () => invoke("skills.list"),
    install: (id) => invoke("skills.install", id),
    setEnabled: (id, enabled) => invoke("skills.setEnabled", id, enabled),
    remove: (id) => invoke("skills.remove", id),
    chooseFile: () => invoke("skills.chooseFile"),
    checkFile: (path) => invoke("skills.checkFile", path),
    installFile: (path) => invoke("skills.installFile", path),
  },
  devices: {
    status: () => invoke("devices.status"),
    changes: () => invoke("devices.changes"),
    setAccess: (enabled) => invoke("devices.setAccess", enabled),
    setLock: (locked) => invoke("devices.setLock", locked),
    setRemote: (enabled, confirmed) => invoke("devices.setRemote", enabled, confirmed),
    addFirewall: () => invoke("devices.addFirewall"),
    removeFirewall: () => invoke("devices.removeFirewall"),
    openPairing: () => invoke("devices.openPairing"),
    pairing: () => invoke("devices.pairing"),
    closePairing: () => invoke("devices.closePairing"),
    approve: (requestId, grants) => invoke("devices.approve", requestId, grants),
    reject: (requestId) => invoke("devices.reject", requestId),
    setPermissions: (deviceId, grants) => invoke("devices.setPermissions", deviceId, grants),
    disconnect: (deviceId) => invoke("devices.disconnect", deviceId),
    remove: (deviceId) => invoke("devices.remove", deviceId),
  },
  knowledge: {
    list: () => invoke("knowledge.list"),
    chooseFiles: () => invoke("knowledge.chooseFiles"),
    chooseFolder: () => invoke("knowledge.chooseFolder"),
    addFiles: (paths, collection) => invoke("knowledge.addFiles", paths, collection),
    previewFolder: (folder) => invoke("knowledge.previewFolder", folder),
    addFolder: (folder) => invoke("knowledge.addFolder", folder),
    retry: (id) => invoke("knowledge.retry", id),
    remove: (id) => invoke("knowledge.remove", id),
    progress: () => invoke("knowledge.progress"),
    collections: () => invoke("knowledge.collections"),
    setAutoUse: (name, autoUse) => invoke("knowledge.setAutoUse", name, autoUse),
    privateDetails: (id) => invoke("knowledge.privateDetails", id),
    correctDetail: (id, value, hidden) => invoke("knowledge.correctDetail", id, value, hidden),
    setLinkedDocument: (id, change) => invoke("knowledge.setLinkedDocument", id, change),
    levels: () => invoke("knowledge.levels"),
    setCollectionLevel: (name, level, confirmed) => invoke("knowledge.setCollectionLevel", name, level, confirmed),
    setDocLevel: (id, level, confirmed) => invoke("knowledge.setDocLevel", id, level, confirmed),
    searchModel: () => invoke("knowledge.searchModel"),
    downloadSearchModel: () => invoke("knowledge.downloadSearchModel"),
    savedDraft: (conversationId, messageId) => invoke("knowledge.savedDraft", conversationId, messageId),
    save: (input) => invoke("knowledge.save", input),
    saved: (docId) => invoke("knowledge.saved", docId),
    editSaved: (docId, patch) => invoke("knowledge.editSaved", docId, patch),
    savedLinks: (docId) => invoke("knowledge.savedLinks", docId),
    // A dropped file's place on disk; only the path string crosses to the backend, never the file.
    pathOf: (file) => {
      try {
        return webUtils.getPathForFile(file as File);
      } catch {
        return "";
      }
    },
  },
  // Files in a conversation (B3): the picker runs in main; for a drop or a paste the path of each
  // File is worked out here. The window never passes a path of its own.
  attachments: {
    list: (conversationId) => invoke("attachments.list", conversationId),
    pick: (conversationId) => invoke("attachments.pick", conversationId),
    add: async (conversationId, files) => {
      const paths: string[] = [];
      const refused: Array<{ name: string; reason: string }> = [];
      for (const file of files) {
        let path = "";
        try {
          path = webUtils.getPathForFile(file as File);
        } catch {
          path = "";
        }
        if (path) paths.push(path);
        else
          refused.push({
            name: String((file as File).name ?? "").slice(0, 260) || "Item",
            reason: "This is not a file on this computer, so AIOS cannot add it.",
          });
      }
      if (!paths.length) return { files: [], refused };
      const added = await invoke("attachments.addPaths", conversationId, paths.slice(0, 50));
      return { files: added.files, refused: [...added.refused, ...refused] };
    },
    remove: (conversationId, fileId) => invoke("attachments.remove", conversationId, fileId),
    keep: (conversationId, fileId) => invoke("attachments.keep", conversationId, fileId),
  },
  documents: {
    list: (conversationId) => invoke("documents.list", conversationId),
    forProject: (projectId) => invoke("documents.forProject", projectId),
    get: (id) => invoke("documents.get", id),
    content: (id, version) => invoke("documents.content", id, version),
    progress: (id) => invoke("documents.progress", id),
    intent: (conversationId, text) => invoke("documents.intent", conversationId, text),
    plan: (conversationId, input) => invoke("documents.plan", conversationId, input),
    estimate: (conversationId, kind, sections) => invoke("documents.estimate", conversationId, kind, sections),
    updatePlan: (id, plan) => invoke("documents.updatePlan", id, plan),
    write: (id, allowed, sendOnce) => invoke("documents.write", id, allowed, sendOnce),
    change: (id, text, allowed, sendOnce) => invoke("documents.change", id, text, allowed, sendOnce),
    stop: (id) => invoke("documents.stop", id),
    remove: (id) => invoke("documents.remove", id),
    saveTarget: (id) => invoke("documents.saveTarget", id),
    answerSaveTarget: (messageId) => invoke("documents.answerSaveTarget", messageId),
    saveCopy: (id, input) => invoke("documents.saveCopy", id, input),
    saveAnswer: (messageId, input) => invoke("documents.saveAnswer", messageId, input),
    showInFolder: (path) => invoke("documents.showInFolder", path),
  },
  evidence: {
    list: (projectId) => invoke("evidence.list", projectId),
    status: () => invoke("evidence.status"),
    stream: () => invoke("evidence.stream"),
    checkpoints: () => invoke("evidence.checkpoints"),
    export: (input) => invoke("evidence.export", input),
  },
  models: {
    catalogue: () => invoke("models.catalogue"),
    installed: () => invoke("models.installed"),
    chooseFile: () => invoke("models.chooseFile"),
    importFile: (path, entryId) => invoke("models.importFile", path, entryId),
    packageFiles: () => invoke("models.packageFiles"),
    installPackageFile: (fileName) => invoke("models.installPackageFile", fileName),
    download: (entryId) => invoke("models.download", entryId),
    downloads: () => invoke("models.downloads"),
    pauseDownload: (entryId) => invoke("models.pauseDownload", entryId),
    resumeDownload: (entryId) => invoke("models.resumeDownload", entryId),
    cancelDownload: (entryId) => invoke("models.cancelDownload", entryId),
    remove: (id) => invoke("models.remove", id),
    hardware: (refresh) => invoke("models.hardware", refresh),
    engine: () => invoke("models.engine"),
    startEngine: (modelId) => invoke("models.startEngine", modelId),
    benchmark: () => invoke("models.benchmark"),
  },
  voice: {
    status: () => invoke("voice.status"),
    downloadModel: () => invoke("voice.downloadModel"),
    start: (languages) => invoke("voice.start", languages),
    audio: (sessionId, pcm) => invoke("voice.audio", sessionId, pcm),
    finish: (sessionId) => invoke("voice.finish", sessionId),
    cancel: (sessionId) => invoke("voice.cancel", sessionId),
    recordingStart: (seconds, languages) => invoke("voice.recordingStart", seconds, languages),
    recordingAudio: (id, pcm) => invoke("voice.recordingAudio", id, pcm),
    recordingEnd: (id) => invoke("voice.recordingEnd", id),
    recordingProgress: (id) => invoke("voice.recordingProgress", id),
    recordingStop: (id) => invoke("voice.recordingStop", id),
    recordingTake: (id, target) => invoke("voice.recordingTake", id, target),
    recordingDiscard: (id) => invoke("voice.recordingDiscard", id),
  },
  media: {
    status: () => invoke("media.status"),
    list: (projectId) => invoke("media.list", projectId),
    create: (projectId, input) => invoke("media.create", projectId, input),
    get: (id) => invoke("media.get", id),
    content: (id) => invoke("media.content", id),
    cancel: (id) => invoke("media.cancel", id),
    save: (id) => invoke("media.save", id),
    remove: (id) => invoke("media.remove", id),
  },
};

contextBridge.exposeInMainWorld("aios", bridge);
