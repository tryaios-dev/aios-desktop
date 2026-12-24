import { z } from "zod";
import { AllowlistEntry, CatalogueCheck, Id, MaskingSettings, MaskingTerm, NamesModel, Settings, SettingsPatch } from "@aios/bridge-contract";
import { checkForUpdate, installOnClose, takeUpdateOutcome } from "../updater.js";
import type { Handler } from "./index.js";

export const settingsHandlers: Record<string, Handler> = {
  "settings.get": async (b) => Settings.parse(await b.client.request("GET", "/settings")),
  "settings.update": async (b, patch) =>
    Settings.parse(await b.client.request("PATCH", "/settings", SettingsPatch.parse(patch))),
  "settings.network": async (b) => z.array(AllowlistEntry).parse(await b.client.request("GET", "/system/network")),
  "settings.checkForUpdates": async (b) => Settings.parse(await checkForUpdate(b, true)),
  "settings.installUpdate": async (b) => {
    const settings = Settings.parse(await b.client.request("GET", "/settings"));
    const version = settings.update_available?.version;
    return { scheduled: version ? installOnClose(version) : false };
  },
  "settings.updateOutcome": async () => takeUpdateOutcome(),
  "settings.checkCatalogue": async (b) =>
    CatalogueCheck.parse(await b.client.request("POST", "/models/catalogue/check", { manual: true })),
  // What is hidden before a message goes to a cloud AI model (prompt masking).
  "settings.masking": async (b) => MaskingSettings.parse(await b.client.request("GET", "/settings/masking")),
  "settings.updateMasking": async (b, categories) =>
    MaskingSettings.parse(
      await b.client.request("PATCH", "/settings/masking", {
        categories: z.record(z.string().regex(/^[A-Z_]{1,32}$/), z.boolean()).parse(categories),
      }),
    ),
  "settings.namesModel": async (b) => NamesModel.parse(await b.client.request("GET", "/settings/names-model")),
  "settings.downloadNamesModel": async (b) =>
    NamesModel.parse(await b.client.request("POST", "/settings/names-model/download")),
  "settings.maskingTerms": async (b, workspaceId) =>
    z.array(MaskingTerm).parse(await b.client.request("GET", `/workspaces/${Id.parse(workspaceId)}/masking-terms`)),
  "settings.addMaskingTerm": async (b, workspaceId, term, kind) =>
    MaskingTerm.parse(
      await b.client.request("POST", `/workspaces/${Id.parse(workspaceId)}/masking-terms`, {
        term: z.string().min(1).max(200).parse(term),
        kind: z.enum(["hide", "allow"]).parse(kind),
      }),
    ),
  "settings.removeMaskingTerm": async (b, workspaceId, termId) => {
    await b.client.request("DELETE", `/workspaces/${Id.parse(workspaceId)}/masking-terms/${Id.parse(termId)}`);
  },
};
