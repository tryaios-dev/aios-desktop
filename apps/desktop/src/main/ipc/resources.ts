import { clipboard, shell } from "electron";
import { z } from "zod";
import { Id, LinkedResource, PriceList, SearchService } from "@aios/bridge-contract";
import type { Handler } from "./index.js";

const resource = (id: unknown) => `/resources/${encodeURIComponent(Id.parse(id))}`;
const limit = z.number().min(0).max(100_000).nullable();
// Printable, no spaces: what an API key (bearer token) can hold. Same rule as the backend.
const apiKey = z.string().regex(/^[\x21-\x7e]{16,512}$/);
// A web search service's search language code (Staan's market, Brave's search_lang).
const language = z.string().regex(/^[a-z]{2}(-[a-z]{2,4})?$/);

/**
 * The providers' own sites (price pages and API key pages, from the price list). Only these open,
 * straight in the browser: they are pages AIOS names, not links from a model's answer, so the
 * "open this link?" question of links in answers does not apply.
 */
const PROVIDER_SITES = new Set([
  "www.anthropic.com",
  "platform.claude.com",
  "openai.com",
  "platform.openai.com",
  "ai.google.dev",
  "aistudio.google.com",
  "mistral.ai",
  "console.mistral.ai",
  "api-docs.deepseek.com",
  "platform.deepseek.com",
  "platform.moonshot.ai",
  "docs.perplexity.ai",
  "www.perplexity.ai",
  "staan.ai",
  "docs.staan.ai",
  "brave.com",
  "api-dashboard.search.brave.com",
]);
const providerPage = z
  .string()
  .max(2000)
  .transform((raw) => new URL(raw))
  .refine((url) => url.protocol === "https:" && PROVIDER_SITES.has(url.hostname) && !url.username && !url.password);

/**
 * Add resources to my AI. The API key never reaches the window (invariant 3): the person copies
 * it, main reads it from the clipboard here, sends it to the backend (which checks it with the
 * provider and keeps it only in the OS key store) and then empties the clipboard. It is never
 * logged or returned.
 */
export const resourcesHandlers: Record<string, Handler> = {
  "resources.list": async (b) => z.array(LinkedResource).parse(await b.client.request("GET", "/resources")),
  // The key the person copied (Option 1: their own account; AIOS provides no key). The clipboard is
  // emptied only when its key was sent.
  "resources.link": async (b, id, monthlyLimit, searchLanguage) => {
    const chosen = language.optional().parse(searchLanguage ?? undefined);
    const key = apiKey.safeParse(clipboard.readText().trim());
    const linked = LinkedResource.parse(
      await b.client.request("POST", `${resource(id)}/link`, {
        api_key: key.success ? key.data : null,
        monthly_limit: limit.parse(monthlyLimit),
        ...(chosen ? { language: chosen } : {}),
      }),
    );
    if (key.success) clipboard.clear();
    return linked;
  },
  "resources.unlink": async (b, id) => {
    await b.client.request("DELETE", resource(id));
  },
  "resources.setLimit": async (b, id, monthlyLimit) =>
    LinkedResource.parse(
      await b.client.request("PATCH", resource(id), { monthly_limit: limit.parse(monthlyLimit) }),
    ),
  "resources.setLanguage": async (b, id, searchLanguage) =>
    LinkedResource.parse(
      await b.client.request("PATCH", `${resource(id)}/language`, { language: language.parse(searchLanguage) }),
    ),
  "resources.searchServices": async (b) =>
    z.array(SearchService).parse(await b.client.request("GET", "/resources/search-services")),
  "resources.prices": async (b) => PriceList.parse(await b.client.request("GET", "/resources/prices")),
  "resources.checkPrices": async (b) =>
    PriceList.parse(await b.client.request("POST", "/resources/prices/check")),
  "resources.openPage": async (_b, url) => {
    const page = providerPage.safeParse(url);
    if (!page.success) return false;
    await shell.openExternal(page.data.toString());
    return true;
  },
};
