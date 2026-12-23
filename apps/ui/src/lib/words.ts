/**
 * Plain-language helpers shared by every screen. The vocabulary is fixed in
 * docs/GLOSSARY.md; change words there first, then here.
 */
import type { Benchmark, CatalogueEntry, EngineBuild, Hardware, InstalledModel, ModelFit, ModelTier, Settings } from './types'
import { catalogueEntry } from '@/data/catalogue'
import { relativeTime } from './format'

/** Size word people see instead of "small tier" / "medium tier". */
export function sizeWord(tier: ModelTier): 'Light' | 'Standard' | 'Large' {
  return tier === 'small' ? 'Light' : tier === 'medium' ? 'Standard' : 'Large'
}

/** "Standard · Qwen3 8B": the size word first, the real model name always after it. */
export function modelLabel(model: Pick<InstalledModel, 'tier' | 'name'> | Pick<CatalogueEntry, 'tier' | 'name'> | undefined | null): string {
  if (!model) return 'No AI model'
  return `${sizeWord(model.tier)} · ${model.name}`
}

export function modelLabelById(id: string | null | undefined, installed: InstalledModel[]): string {
  const m = installed.find((x) => x.id === id) ?? catalogueEntry(id)
  return m ? modelLabel(m) : 'No AI model'
}

/** What each size is good for, in one line. */
export function sizeBlurb(tier: ModelTier): string {
  if (tier === 'small') return 'Quick answers, rewriting and short summaries. Runs on most computers.'
  if (tier === 'medium') return 'Better at longer drafts, careful summaries and working a problem through.'
  return 'The strongest answers. Needs a strong graphics card and a lot of memory.'
}

export type Fit = 'well' | 'slowly' | 'no'

/** The backend's verdict for one model on this computer (GET /system/hardware). */
export function modelFit(entry: Pick<CatalogueEntry, 'entry_id'>, hw: Hardware): ModelFit | undefined {
  return hw.models?.find((m) => m.entry_id === entry.entry_id)
}

/** Writing speed in words a second (about three words for every four tokens). */
export function wordsPerSecond(tokensPerSecond: number): number {
  return Math.max(1, Math.round(tokensPerSecond * 0.75))
}

/**
 * The longest message a local AI model takes, from the backend's budget (G-04, ADR 0017): the
 * context the engine is started with, less the answer's reserve and the AIOS system prompt.
 * The backend owns these figures; services/backend/tests/test_g04_tokens.py keeps them equal.
 */
export const ENGINE_CONTEXT_TOKENS = 16384
export const ANSWER_RESERVE_TOKENS = 1500
export const SYSTEM_PROMPT_TOKENS = 220
/**
 * Words per token in the strictest case: the backend estimates (characters / 3.5, plus 20%) and
 * a word takes 7 characters with its space (long Italian or German words).
 */
const WORDS_PER_TOKEN = 3.5 / (7 * 1.2)

/** "about 6,000 words", rounded down to a thousand, so a message of that length fits. */
export function messageLimitWords(contextLength: number): number {
  const tokens = Math.min(contextLength, ENGINE_CONTEXT_TOKENS) - ANSWER_RESERVE_TOKENS - SYSTEM_PROMPT_TOKENS
  return Math.max(0, Math.floor((tokens * WORDS_PER_TOKEN) / 1000) * 1000)
}

/**
 * How a model will run on this computer, as a person would say it. The backend decides
 * (where it fits, how fast it writes); this only words it.
 */
export function fitOnThisComputer(entry: CatalogueEntry, hw: Hardware): { fit: Fit; line: string } {
  const f = modelFit(entry, hw)
  if (!f) return { fit: 'no', line: 'Not checked on this computer yet' }
  if (f.fit === 'no') {
    return { fit: 'no', line: f.reason === 'disk' ? 'Not enough free space on this computer' : 'Not enough memory on this computer' }
  }
  const words = f.tokens_per_second ? `about ${wordsPerSecond(f.tokens_per_second)} words a second` : ''
  if (f.fit === 'well') return { fit: 'well', line: words ? `Runs well on this computer, ${words}` : 'Runs well on this computer' }
  if (f.reason === 'minimum') {
    const card = entry.min_vram_gb ? ` or ${entry.min_vram_gb} GB on a graphics card` : ''
    return { fit: 'slowly', line: `Runs on this computer, but it is made for ${entry.min_ram_gb} GB of memory${card}. This computer has ${hw.ram_gb} GB.` }
  }
  if (f.reason === 'first_word' && f.first_word_s) {
    return { fit: 'slowly', line: `Runs on this computer, but answers take about ${Math.round(f.first_word_s)} seconds to start` }
  }
  return { fit: 'slowly', line: words ? `Runs on this computer, slowly: ${words}` : 'Runs on this computer, slowly' }
}

/** Speed in words. The raw figures stay in Details. */
export function speedWords(b: Benchmark | undefined): { headline: string; line: string } {
  if (!b) return { headline: 'Not measured yet', line: 'Run a speed test to see how fast answers arrive on this computer.' }
  if (b.tokens_per_second >= 25) return { headline: 'Fast', line: 'Text arrives about as fast as you can read it.' }
  if (b.tokens_per_second >= 8) return { headline: 'Steady', line: 'Text arrives a little slower than you read. Long answers take a moment.' }
  return { headline: 'Slow', line: 'Expect a sentence every few seconds. Short questions work best.' }
}

export function waitWords(b: Benchmark | undefined): string {
  if (!b) return ''
  const s = b.time_to_first_token_ms / 1000
  if (s < 1) return 'Answers start almost at once.'
  if (s < 4) return `Answers start after about ${Math.round(s)} seconds.`
  return `Answers start after about ${Math.round(s)} seconds, longer in a long conversation.`
}

export type BackupTone = 'ok' | 'due' | 'none'

/** One status for the sidebar, Home and Settings. */
export function backupStatus(settings: Pick<Settings, 'last_backup_at' | 'backup_location'>, now = Date.now()): { tone: BackupTone; label: string; detail: string } {
  if (!settings.last_backup_at) {
    return { tone: 'none', label: 'No backup yet', detail: 'If this computer fails, your conversations are gone.' }
  }
  const days = Math.floor((now - new Date(settings.last_backup_at).getTime()) / 86400000)
  const when = relativeTime(settings.last_backup_at, now)
  if (days >= 14) return { tone: 'due', label: `Last backup ${when}`, detail: 'Work since then is not protected. Back up again.' }
  return { tone: 'ok', label: `Backed up ${when}`, detail: settings.backup_location ? `To ${settings.backup_location}` : '' }
}

/** The promise AIOS makes everywhere, in the one wording agreed on 12 November 2026. */
export const PROMISE = 'Nothing leaves this computer unless you say so.'

/** Where documents go, said wherever a hint about files is useful. */
export const FILES_HINT = 'Add documents in My secure knowledge, or paste text straight into a message.'

/** True when the engine runs on the graphics card (any GPU build: Vulkan, or Metal on macOS). */
export function onGpuBuild(build: EngineBuild | null | undefined): boolean {
  return build != null && build !== 'cpu'
}

/** A graphics card's own memory as the screens show it. A graphics processor that shares the
 * system memory (Apple silicon) has none of its own, so it says so instead of "0 GB". */
export function graphicsMemoryWords(hw: Hardware): string {
  if (!hw.gpu) return 'None'
  return hw.unified_memory ? 'Shared with the processor' : `${hw.gpu.vram_gb} GB`
}

/** ", and 8 GB on the graphics card" after the system memory when a model does not fit; nothing
 * when the graphics processor shares the system memory or has no memory of its own. */
export function graphicsMemoryClause(hw: Hardware): string {
  return hw.gpu && !hw.unified_memory && hw.gpu.vram_gb > 0 ? `, and ${hw.gpu.vram_gb} GB on the graphics card` : ''
}

/** The name of a GPU build as the screens show it: "Metal" on macOS, otherwise "Vulkan". */
export function gpuBuildName(build: EngineBuild | null | undefined): string {
  return build === 'metal' ? 'Metal' : 'Vulkan'
}
