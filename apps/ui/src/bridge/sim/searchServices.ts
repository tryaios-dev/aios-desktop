import type { SearchService } from "@aios/bridge-contract";

const ENGLISH: Array<[string, string]> = [
  ["au", "Australia"],
  ["ca", "Canada"],
  ["fr", "France"],
  ["in", "India"],
  ["ie", "Ireland"],
  ["nz", "New Zealand"],
  ["sg", "Singapore"],
  ["za", "South Africa"],
  ["gb", "United Kingdom"],
  ["us", "United States"],
];

/** The web search services the browser preview offers (the desktop app gets them from the backend,
 * aios_backend/websearch/services.py). */
export const SIM_SEARCH_SERVICES: SearchService[] = [
  {
    id: "staan",
    name: "Staan",
    company: "European Search Perspective",
    host: "api.staan.ai",
    currency: "EUR",
    price: 0.004,
    free: 4,
    limits: [4, 10, 25, 50],
    languages: [
      ...ENGLISH.map(([c, country]) => ({ code: `en-${c}`, name: `English (${country})` })),
      { code: "fr-fr", name: "French (France)" },
      { code: "de-de", name: "German (Germany)" },
    ],
    default_language: "en-gb",
    checked: "2026-12-07",
  },
  {
    id: "brave",
    name: "Brave Search",
    company: "Brave Software",
    host: "api.search.brave.com",
    currency: "USD",
    price: 0.005,
    free: 5,
    limits: [5, 10, 25, 50],
    languages: [
      { code: "en", name: "English" },
      { code: "en-gb", name: "English (United Kingdom)" },
      { code: "fr", name: "French" },
      { code: "de", name: "German" },
      { code: "it", name: "Italian" },
      { code: "ro", name: "Romanian" },
      { code: "es", name: "Spanish" },
    ],
    default_language: "en",
    checked: "2026-12-08",
  },
];
