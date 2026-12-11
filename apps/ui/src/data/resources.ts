import type { ResourceEntry } from '@/lib/types'

/**
 * What "Add resources to my AI" lists (Option 1): AI models in the cloud a person links with
 * their own account and pays the provider for directly. AIOS adds nothing. The prices are not
 * here: they come from the dated price list the backend ships (aios_backend/provider_prices.json).
 * The ids are the backend's (aios_backend/linked_config.py SPECS).
 */
export const RESOURCES: ResourceEntry[] = [
  {
    id: 'claude',
    kind: 'model',
    name: 'Claude',
    provider: 'Anthropic',
    short: 'Anthropic',
    line: 'Fable, Opus, Sonnet and Haiku. Pick the model for each conversation, each at its own price.',
    good_for: ['Careful writing', 'Code', 'Long documents'],
    based: 'the United States',
    key: 'Anthropic API key',
    console: 'the Claude Console',
  },
  {
    id: 'chatgpt',
    kind: 'model',
    name: 'ChatGPT',
    provider: 'OpenAI',
    short: 'OpenAI',
    line: 'GPT-6.2 Astra and Sol, and GPT-6.1 Terra. Pick the model for each conversation.',
    good_for: ['Everyday questions', 'Code', 'Analysis'],
    based: 'the United States',
    key: 'OpenAI API key',
    console: 'the OpenAI Platform',
  },
  {
    id: 'gemini-3-pro',
    kind: 'model',
    name: 'Gemini 3.1 Pro',
    provider: 'Google',
    short: 'Google',
    line: 'Reads very large amounts at once: whole folders, long recordings.',
    good_for: ['Very large document sets', 'Video and audio', 'Research'],
    based: 'the United States',
    key: 'Google Gemini API key',
    console: 'Google AI Studio',
  },
  {
    id: 'mistral',
    kind: 'model',
    name: 'Mistral',
    provider: 'Mistral AI',
    short: 'Mistral',
    line: 'Mistral Large and Medium, made in Europe. Pick the model for each conversation.',
    good_for: ['European languages', 'Drafting', 'Summaries'],
    based: 'France',
    key: 'Mistral API key',
    console: 'the Mistral console',
  },
  {
    id: 'deepseek-v4',
    kind: 'model',
    name: 'DeepSeek V4',
    provider: 'DeepSeek',
    short: 'DeepSeek',
    line: 'A strong all-rounder for long documents and careful reasoning.',
    good_for: ['Long reports', 'Research', 'Code'],
    based: 'China',
    key: 'DeepSeek API key',
    console: 'the DeepSeek Platform',
  },
  {
    id: 'kimi-k2',
    kind: 'model',
    name: 'Kimi K3',
    provider: 'Moonshot AI',
    short: 'Moonshot',
    line: 'Fast and inexpensive for everyday drafting at volume.',
    good_for: ['Bulk drafting', 'Translation', 'Summaries'],
    based: 'China',
    key: 'Moonshot AI API key',
    console: 'the Moonshot AI Platform',
  },
  {
    id: 'perplexity',
    kind: 'model',
    name: 'Perplexity',
    provider: 'Perplexity AI',
    short: 'Perplexity',
    line: 'Sonar answers from the web as it is today, with its sources.',
    good_for: ['Current events', 'Research', 'Fact checks'],
    based: 'the United States',
    key: 'Perplexity API key',
    console: 'Perplexity’s API settings',
  },
]

/**
 * Video made in the cloud, linked the same way (its own key, asked before every video) and used in
 * Images & video. Not one of the seven AI models of Option 1: it keeps working as before.
 */
export const VIDEO_RESOURCES: ResourceEntry[] = [
  {
    id: 'hunyuan-video',
    kind: 'video',
    name: 'Hunyuan Video',
    provider: 'fal.ai',
    short: 'fal.ai',
    line: 'Tencent’s video model, run by fal.ai. Makes short videos from a description in Images & video.',
    good_for: ['Video'],
    based: 'the United States',
    key: 'fal.ai API key',
    console: 'the fal.ai dashboard',
  },
]

/**
 * Web search services (designs "AIOS Web Search"): the AI looks things up with the person's own key,
 * one service at a time, after the person checks the words. Prices, languages and limits come from
 * the backend (GET /resources/search-services, aios_backend/websearch/services.py).
 */
export const SEARCH_RESOURCES: ResourceEntry[] = [
  {
    id: 'staan',
    kind: 'search',
    name: 'Staan',
    provider: 'Staan',
    short: 'Staan',
    line: 'A European search service, run by Qwant and Ecosia. Searches in English, French and German.',
    good_for: ['News', 'Prices', 'Opening hours'],
    based: 'France',
    key: 'Staan key',
    console: 'the Staan console',
  },
  {
    id: 'brave',
    kind: 'search',
    name: 'Brave Search',
    provider: 'Brave',
    short: 'Brave',
    line: 'An independent search index from Brave Software. Searches in many languages, Romanian included.',
    good_for: ['News', 'Prices', 'Other languages'],
    based: 'the United States',
    key: 'Brave Search API key',
    console: 'Brave’s API dashboard',
  },
]

/** Where the person makes a key for each search service, and that page's site as the button names it. */
export const SEARCH_KEY_PAGES: Record<string, { url: string; site: string; signUp: string }> = {
  staan: { url: 'https://staan.ai', site: 'staan.ai', signUp: 'Staan asks for your name, email and phone number.' },
  brave: { url: 'https://api-dashboard.search.brave.com', site: 'Brave’s API dashboard', signUp: 'Brave asks for your name, email, address and a payment card.' },
}

export const resourceById = (id: string) => RESOURCES.find((r) => r.id === id) ?? VIDEO_RESOURCES.find((r) => r.id === id) ?? SEARCH_RESOURCES.find((r) => r.id === id)

/**
 * "What do you want to do?" The guide starts from the job, not the product.
 * `local` means this computer can do it: the honest answer is then that no
 * extra resource is needed. A job no linkable AI model does says so (`suggest` empty).
 */
export interface GuideTask {
  id: string
  label: string
  /** A sentence that repeats the job back, used in the recommendation. */
  job: string
  local: boolean
  /** Resource ids to suggest, best first, when this computer is not enough. */
  suggest: string[]
  why: string
}

export const GUIDE_TASKS: GuideTask[] = [
  { id: 'write', label: 'Write, summarise or answer questions', job: 'writing, summarising and answering questions', local: true, suggest: [], why: 'Your AI model already does this well on this computer. You do not need anything extra, and nothing has to leave this computer.' },
  { id: 'documents', label: 'Work through a very large set of documents', job: 'working through a very large set of documents', local: false, suggest: ['gemini-3-pro', 'deepseek-v4'], why: 'A few hundred pages is fine here. Thousands of pages at once need an AI model that can hold far more in mind than this computer can.' },
  { id: 'video', label: 'Make or finish a video', job: 'making or finishing a video', local: false, suggest: ['hunyuan-video'], why: 'Video needs far more computing power than a laptop or office PC has.' },
  { id: 'images', label: 'Create images', job: 'creating images', local: false, suggest: [], why: 'None of the AI models you can link here creates images yet.' },
  { id: 'research', label: 'Write a long, careful research report', job: 'writing a long, careful research report', local: false, suggest: ['deepseek-v4', 'gemini-3-pro'], why: 'Your AI model can draft this, but a larger one reasons through long material more reliably.' },
  { id: 'code', label: 'Write or review a lot of code', job: 'writing or reviewing a lot of code', local: false, suggest: ['deepseek-v4', 'kimi-k2'], why: 'Short scripts are fine here. Large codebases go better with a bigger AI model.' },
]

/** US dollars as the providers write them: "$2", "$0.70", "$2.10". */
export function formatUsd(value: number): string {
  const whole = Number.isInteger(value)
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: 2 }).format(value)
}

/** Money spent or a limit: always with cents ("$0.83", "$25.00"). */
export function formatDollars(value: number): string {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)
}

/** Money in a resource's own currency, always with cents: "€4.96", "$5.00". */
export function formatMoney(value: number, currency: 'EUR' | 'USD' = 'USD'): string {
  return new Intl.NumberFormat(currency === 'EUR' ? 'en-IE' : 'en-US', { style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)
}

/** A limit choice in its currency, whole when it is whole: "€4", "$10". */
export function formatLimit(value: number, currency: 'EUR' | 'USD' = 'USD'): string {
  const whole = Number.isInteger(value)
  return new Intl.NumberFormat(currency === 'EUR' ? 'en-IE' : 'en-US', { style: 'currency', currency, minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: 3 }).format(value)
}

/** An estimated cost: "less than $0.01" below a cent. */
export function formatCost(value: number): string {
  return value < 0.01 ? 'less than $0.01' : formatDollars(value)
}
