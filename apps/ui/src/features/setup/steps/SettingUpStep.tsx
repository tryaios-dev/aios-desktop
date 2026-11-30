import type * as React from 'react'
import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Pause, Play, RotateCw } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { useStore } from '@/lib/store'
import type { ModelTier } from '@/lib/types'
import { formatBytes, formatDuration, formatSpeed } from '@/lib/format'
import { modelLabel } from '@/lib/words'
import { cn } from '@/lib/cn'
import { Button } from '@/components/ui/button'
import { Hash, KeyValue, Mono } from '@/components/ui/layout'
import { DrawnTick, ProgressBar, timeLeftWords, useTransferStats } from '@/components/app/InstallProgress'
import { Vignette } from '@/components/app/Vignettes'
import { useVoiceStatus } from '@/features/voice/useVoiceModel'
import { Disclosure, Plate, StepBody, StepFooter, StepHeading } from '../SetupFrame'
import { GIB, WORKING_SPACE_BYTES, spaceNeededGb, tierEntry } from '../tiers'
import { beginSetup, chooseModel, retrySetup, useSetupRun } from '../setupRun'
import { LINES, isSettled, progress, subSteps, type Facts, type LineState, type ModelState, type SubStep } from '../setupSteps'
import { useOneByOne } from '../useOneByOne'

const EASE: [number, number, number, number] = [0.2, 0.7, 0.2, 1]

/**
 * Step 3. Shows everything AIOS is putting on this computer, one line per part, each with the
 * state the backend reports (findings 4 and 5). The work itself started when the person pressed
 * Continue on "Your computer" (setupRun.ts), so the AI model is already downloading (finding 6).
 * A line shows once its part has started; the title names a part that is running; the
 * percentage covers every part.
 */
export function SettingUpStep({ note, tier, skipped, onSkip, onUnskip, onBack, onContinue }: { note?: string; tier: ModelTier; skipped: boolean; onSkip: () => void; onUnskip: () => void; onBack: () => void; onContinue: () => void }) {
  const entry = tierEntry(tier)
  const entryId = entry.entry_id
  const hw = useStore((s) => s.hardware)
  const download = useStore((s) => s.downloads[entryId])
  const installed = useStore((s) => s.installedModels.some((m) => m.id === entryId))
  const run = useSetupRun((s) => s.steps)
  const [fromFile, setFromFile] = useState(false)
  const stats = useTransferStats(download, entry.size_bytes)
  const voice = useVoiceStatus()
  const voiceAsked = useSetupRun((s) => s.voiceAsked)
  const queryClient = useQueryClient()
  useEffect(() => {
    if (voiceAsked) void queryClient.invalidateQueries({ queryKey: ['voice-status'] })
  }, [voiceAsked, queryClient])

  // Opened straight on this step (setup reopened here): start the work now.
  useEffect(() => {
    beginSetup(skipped ? null : entryId)
  }, [entryId, skipped])

  const needGb = spaceNeededGb(entry)
  const enoughSpace = installed || hw.free_disk_gb * GIB >= entry.size_bytes + WORKING_SPACE_BYTES
  const toFreeGb = Math.max(1, needGb - hw.free_disk_gb)

  const start = () => {
    if (enoughSpace) api.models.download(entryId)
  }

  const status = download?.status
  const verifying = status === 'verifying'
  const failed = status === 'failed'
  const damaged = failed && download?.error_kind === 'damaged'
  const paused = status === 'paused'
  const downloading = status === 'downloading'

  const model: ModelState = installed ? 'ready' : skipped ? 'skipped' : !download && !enoughSpace ? 'no-space' : verifying ? 'checking' : damaged ? 'damaged' : failed ? 'dropped' : paused ? 'paused' : fromFile ? 'copying' : 'adding'

  const figures =
    model === 'adding' && download
      ? [`${formatBytes(stats.received)} of ${formatBytes(stats.total)}`, stats.speedBps !== null ? formatSpeed(stats.speedBps) : 'connecting', stats.etaSeconds !== null ? `${timeLeftWords(stats.etaSeconds).toLowerCase()} left` : 'working out the time left'].join(' · ')
      : null
  const modelDetail =
    model === 'paused' ? `${formatBytes(stats.received)} of ${formatBytes(stats.total)} is saved`
    : model === 'dropped' ? `${formatBytes(stats.received)} has arrived and is saved`
    : model === 'no-space' ? `It needs ${needGb} GB free. This computer has ${hw.free_disk_gb} GB`
    : model === 'adding' && !download ? 'Starting'
    : (figures ?? `${modelLabel(entry)}, ${formatBytes(entry.size_bytes)}`)

  const voiceModel = voice?.model.status
  const voiceFacts: Facts['voice'] =
    voice && voice.state === 'not_built'
      ? null
      : voiceModel === 'ready'
        ? { state: 'ready', fraction: 1 }
        : voiceModel === 'failed'
          ? { state: 'failed', fraction: 1 }
          : voiceModel === 'verifying'
            ? { state: 'checking', fraction: 1 }
            : voice && voice.model.received_bytes > 0
              ? { state: 'downloading', fraction: voice.model.received_bytes / Math.max(1, voice.model.total_bytes), detail: `${formatBytes(voice.model.received_bytes)} of ${formatBytes(voice.model.total_bytes)}` }
              : { state: 'waiting', fraction: 0 }

  const facts: Facts = { run, model, modelDetail, modelFraction: stats.total ? stats.received / stats.total : 0, voice: voiceFacts }
  const p = progress(facts)
  // Each part opens by itself while it runs, shows its jobs ticking, and closes once done.
  // The backend does every part at once; the screen shows them one by one, in order.
  const { cursor, current } = useOneByOne(p.all)
  const shown = p.all.slice(0, cursor + 1)
  const percent = p.percent
  const finished = p.finished && cursor >= p.all.length
  const featuredId = current?.id ?? null
  const featured = featuredId ? LINES[featuredId] : null
  const ready = shown.filter((l) => l.state === 'done').length
  const moving = p.lines.some((l) => l.state === 'current')
  const anyFailed = p.lines.some((l) => l.state === 'failed' && ['storage', 'knowledge', 'rules', 'activity'].includes(l.id))

  const useInstallerFile = () => {
    api.models.cancel(entryId)
    setFromFile(true)
    // The installer package first; otherwise the person picks the file.
    void api.models.installFromPackage(entryId).then((done) => {
      if (!done) void api.models.importOffline(entryId)
    })
  }

  const skip = () => {
    // Keep what has arrived so far; it can be carried on later from AI models.
    chooseModel(null)
    onSkip()
  }

  const resumeAfterSkip = () => {
    onUnskip()
    chooseModel(entryId)
    if (download && status !== 'downloading') {
      if (damaged) api.models.download(entryId)
      else api.models.resume(entryId)
    } else if (!download) start()
  }

  const canUseFile = !installed && !verifying && !skipped && !fromFile && (!!download || !enoughSpace)
  const canSkip = !installed && !verifying && !skipped

  // One sentence and one button for anything that needs the person.
  let attention: { tone: 'brass' | 'deny'; text: string; action: React.ReactNode } | null = null
  if (anyFailed) attention = { tone: 'deny', text: 'Part of setting up did not finish. Trying again usually fixes this.', action: <Button size="sm" variant="primary" leading={<RotateCw className="size-3.5" />} onClick={retrySetup}>Try again</Button> }
  else if (model === 'paused') attention = { tone: 'brass', text: 'What has arrived is saved. Resume when you are ready.', action: <Button size="sm" variant="primary" leading={<Play className="size-3.5" />} onClick={() => api.models.resume(entryId)}>Resume</Button> }
  else if (model === 'dropped') attention = { tone: 'deny', text: 'Check that this computer is online, then carry on from where it stopped.', action: <Button size="sm" variant="primary" leading={<RotateCw className="size-3.5" />} onClick={() => api.models.resume(entryId)}>Carry on</Button> }
  else if (model === 'damaged') attention = { tone: 'deny', text: 'It was damaged or changed on the way. Downloading again usually fixes this.', action: <Button size="sm" variant="primary" leading={<RotateCw className="size-3.5" />} onClick={() => api.models.download(entryId)}>Download again</Button> }
  else if (model === 'no-space') attention = { tone: 'deny', text: `Free about ${toFreeGb} GB, then try again. Nothing has been downloaded yet.`, action: <Button size="sm" variant="primary" leading={<RotateCw className="size-3.5" />} onClick={start}>Try again</Button> }
  else if (model === 'skipped' && enoughSpace) attention = { tone: 'brass', text: 'AIOS will open without chat until an AI model is added.', action: <Button size="sm" onClick={resumeAfterSkip}>{download && !damaged ? 'Carry on downloading' : 'Download it now'}</Button> }

  return (
    <>
      <StepBody className="pb-6 lg:pt-9">
        <StepHeading className="mb-5" note={note} title="Setting up" lede="AIOS is putting everything in place. You can leave it running." />

        <div className="flex flex-col gap-4">
          <Plate as="section" aria-label="Installation" className="overflow-hidden p-0 sm:p-0">
            {/* What is being added right now */}
            <div className="flex min-h-[112px] items-stretch border-b border-line-soft">
              <div className="relative hidden w-[212px] shrink-0 border-r border-line-soft bg-[linear-gradient(180deg,#eef3ee_0%,#f8f8f4_100%)] sm:block">
                <div aria-hidden className="dot-grid absolute inset-0 opacity-70 [mask-image:radial-gradient(70%_85%_at_50%_50%,black,transparent)]" />
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div key={finished || !featuredId ? 'ready' : featuredId} className={cn('absolute inset-0 flex items-center justify-center px-2', moving && 'vg-loop')} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, transition: { duration: 0.12 } }} transition={{ duration: 0.3, ease: EASE }}>
                    {finished || !featured ? (
                      <span className="flex size-14 items-center justify-center rounded-full bg-green text-white shadow-[0_10px_24px_-10px_rgba(30,95,70,0.7)]">
                        <DrawnTick className="size-6" />
                      </span>
                    ) : (
                      <Vignette kind={featured.drawing} />
                    )}
                  </motion.div>
                </AnimatePresence>
              </div>
              <div className="flex min-w-0 flex-1 flex-col justify-center px-5 py-3 sm:px-6" role="status" aria-live="polite">
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div key={finished || !featuredId ? 'ready' : featuredId} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, transition: { duration: 0.1 } }} transition={{ duration: 0.26, ease: EASE }}>
                    {finished || !featured ? (
                      <>
                        <p className="label-mono text-green">All done</p>
                        <h2 className="mt-1 text-xl font-semibold leading-7 tracking-[-0.01em] text-ink">Your AIOS is ready</h2>
                        <p className="mt-1 text-sm leading-5 text-ink-soft">{skipped ? 'Everything is in place except an AI model, which you can add at any time.' : 'Everything below is now on this computer, and it works with no internet.'}</p>
                      </>
                    ) : (
                      <>
                        <p className="label-mono text-green">{current && (current.state === 'paused' || (current.state === 'failed' && !LINES[current.id].optional)) ? 'Waiting for you' : isSettled(current!) ? 'Done' : 'Adding now'}</p>
                        <h2 className="mt-1 text-xl font-semibold leading-7 tracking-[-0.01em] text-ink">{featured.name}</h2>
                        <p className="mt-1 text-sm leading-5 text-ink-soft">{featured.why}</p>
                      </>
                    )}
                  </motion.div>
                </AnimatePresence>
              </div>
            </div>

            {/* Each part once it has started, with its real state. */}
            <ol className="flex flex-col px-5 py-2 sm:px-6" aria-label="What AIOS is putting on this computer">
              {shown.map((l) => (
                <Row key={l.id} state={l.state} title={l.title} detail={l.detail} live={l.live} open={l.id === featuredId} jobs={subSteps(l.id, facts)} />
              ))}
            </ol>

            {/* One progress bar for the whole installation */}
            <div className="border-t border-line-soft bg-paper-raised/70 px-5 py-3.5 sm:px-6">
              <div className="flex items-center gap-4">
                <p className="flex w-[72px] shrink-0 items-baseline font-mono leading-none tabular text-ink" aria-hidden>
                  <span className="text-[30px] font-medium tracking-[-0.03em]">{percent}</span>
                  <span className="ml-0.5 text-base text-ink-50">%</span>
                </p>
                <ProgressBar value={percent} tone={attention?.tone === 'deny' ? 'deny' : model === 'paused' ? 'brass' : 'green'} active={moving && !finished} label="Setting up AIOS" valueText={`${percent} percent. ${ready} of ${p.total} ready.`} />
                <p className="shrink-0 text-sm leading-5 tabular text-ink-soft">
                  <span className="font-medium text-ink">{ready}</span> of {p.total} ready
                </p>
                {model === 'adding' && downloading && (
                  <Button size="sm" variant="ghost" leading={<Pause className="size-3.5" />} onClick={() => api.models.pause(entryId)} className="-mr-2 shrink-0">
                    Pause
                  </Button>
                )}
              </div>
              {attention && (
                <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line-soft pt-3" role={attention.tone === 'deny' ? 'alert' : 'status'}>
                  <p className="flex min-w-0 items-center gap-2.5 text-sm leading-5 text-ink">
                    <span aria-hidden className={cn('size-2 shrink-0 rounded-full', attention.tone === 'deny' ? 'bg-deny' : 'bg-brass')} />
                    {attention.text}
                  </p>
                  <div className="shrink-0">{attention.action}</div>
                </div>
              )}
            </div>
          </Plate>

          {(canUseFile || canSkip) && (
            <p className="flex flex-wrap items-baseline gap-x-5 gap-y-1 px-1 text-sm leading-5">
              {canUseFile && (
                <Button variant="link" className="text-sm" onClick={useInstallerFile}>
                  Use the model file that came with my installer
                </Button>
              )}
              {canSkip && (
                <Button variant="link" className="text-sm text-ink-soft" onClick={skip}>
                  Skip the AI model for now
                </Button>
              )}
            </p>
          )}

          <Disclosure label="Details">
            <KeyValue
              dense
              rows={[
                { k: 'AI model', v: modelLabel(entry) },
                { k: 'File', v: <Mono className="break-all text-ink">{entry.file_name}</Mono> },
                { k: 'Size', v: <Mono className="tabular text-ink">{formatBytes(entry.size_bytes)} · {entry.size_bytes.toLocaleString('en-GB')} bytes</Mono> },
                { k: 'Downloaded from', v: <Mono className="text-ink">{new URL(entry.mirror_url).host}</Mono>, hint: 'Directly from the model’s publisher' },
                ...(downloading
                  ? [
                      { k: 'Speed', v: <Mono className="tabular text-ink">{stats.speedBps !== null ? formatSpeed(stats.speedBps) : 'connecting'}</Mono> },
                      { k: 'Time left', v: <Mono className="tabular text-ink">{stats.etaSeconds !== null ? formatDuration(stats.etaSeconds) : '—'}</Mono> },
                    ]
                  : []),
                { k: 'Resumes', v: 'Yes. An interrupted download carries on from the last byte received.' },
                { k: 'File check', v: 'SHA-256 digest of the file matches the signed catalogue entry' },
                { k: 'Expected digest', v: <Hash value={entry.artifact_digest} /> },
                { k: 'Quantisation', v: <Mono className="text-ink">{entry.quantisation_method}</Mono> },
                { k: 'Licence', v: entry.licence },
              ]}
            />
          </Disclosure>
        </div>
      </StepBody>
      <StepFooter onBack={onBack} primary={{ label: 'Continue', onClick: onContinue, disabled: !finished }} />
    </>
  )
}

type RowState = LineState

/** One job inside the part being added: its number or state mark, what it is, and, for a
 * download, its own progress bar. */
function SubRow({ index, job }: { index: number; job: SubStep }) {
  const percent = job.fraction !== undefined ? Math.floor(job.fraction * 100) : null
  return (
    <li className="flex flex-col gap-1.5">
      <div className="flex items-center gap-3">
        <span
          aria-hidden
          className={cn(
            'flex size-[18px] shrink-0 items-center justify-center rounded-full border font-mono text-[10px] leading-none',
            job.state === 'done' && 'border-green bg-green text-white',
            job.state === 'current' && 'border-green/40 bg-white text-green',
            job.state === 'paused' && 'border-brass bg-brass-soft text-brass-text',
            job.state === 'failed' && 'border-deny bg-deny-soft text-deny',
            (job.state === 'waiting' || job.state === 'skipped') && 'border-line bg-white text-ink-50',
          )}
        >
          {job.state === 'done' ? <DrawnTick className="size-2.5" strokeWidth={2.75} /> : job.state === 'current' ? <span className="size-2 animate-spin rounded-full border-[1.5px] border-green border-t-transparent" /> : index}
        </span>
        <span className={cn('min-w-0 flex-1 truncate text-sm leading-5', job.state === 'waiting' || job.state === 'skipped' ? 'text-ink-soft' : job.state === 'failed' ? 'font-medium text-deny' : 'font-medium text-ink')}>
          {job.label}
          <span className="sr-only">{job.state === 'done' ? ' (done)' : job.state === 'current' ? ' (in progress)' : job.state === 'paused' ? ' (paused)' : job.state === 'failed' ? ' (stopped)' : ' (waiting)'}</span>
        </span>
        <span className="shrink-0 text-xs leading-4 tabular text-ink-50">
          {job.state === 'done' ? 'Done' : job.state === 'waiting' ? 'Waiting' : job.state === 'paused' ? 'Paused' : job.state === 'failed' ? 'Stopped' : percent !== null ? `${percent}%` : 'Working'}
        </span>
      </div>
      {percent !== null && job.state !== 'done' && (
        <div className="flex items-center gap-3 pl-[30px]">
          <ProgressBar size="sm" value={percent} tone={job.state === 'failed' ? 'deny' : job.state === 'paused' ? 'brass' : 'green'} active={job.state === 'current'} label={job.label} valueText={`${percent} percent`} />
        </div>
      )}
      {job.detail && <p className="truncate pl-[30px] text-xs leading-4 tabular text-ink-50">{job.detail}</p>}
    </li>
  )
}

/** One line of the checklist. It arrives with a short fade and its tick is drawn in. */
function Row({ state, title, detail, live, open, jobs }: { state: RowState; title: string; detail?: string; /** The detail is a running figure, not a description. */ live?: boolean; /** Opened by itself while the part runs (useAutoOpen). */ open: boolean; /** What is inside this part. */ jobs: SubStep[] }) {
  return (
    <motion.li className="flex flex-col" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.28, ease: EASE }}>
    <div className="flex h-8 items-center gap-3">
      <span
        aria-hidden
        className={cn(
          'flex size-[18px] shrink-0 items-center justify-center rounded-full border transition-colors duration-(--duration-panel)',
          state === 'done' && 'border-green bg-green text-white',
          state === 'current' && 'border-green/40 bg-white',
          state === 'paused' && 'border-brass bg-brass-soft',
          state === 'failed' && 'border-deny bg-deny-soft',
          state === 'skipped' && 'border-line bg-paper-raised',
          state === 'waiting' && 'border-line bg-white',
        )}
      >
        {state === 'done' && <DrawnTick className="size-2.5" strokeWidth={2.75} />}
        {state === 'current' && <span className="size-2 animate-spin rounded-full border-[1.5px] border-green border-t-transparent" />}
        {state === 'paused' && <span className="size-1.5 rounded-[1px] bg-brass" />}
        {state === 'failed' && <span className="size-1.5 rounded-full bg-deny" />}
      </span>
      <span className="flex min-w-0 flex-1 items-baseline gap-x-2.5">
        <span className={cn('shrink-0 text-sm leading-5', state === 'done' ? 'font-medium text-ink' : state === 'failed' ? 'font-medium text-deny' : state === 'skipped' || state === 'waiting' ? 'text-ink-soft' : 'font-medium text-ink')}>
          {title}
          <span className="sr-only">{state === 'done' ? ' (ready)' : state === 'current' ? ' (in progress)' : state === 'paused' ? ' (on hold)' : state === 'failed' ? ' (stopped)' : state === 'waiting' ? ' (waiting)' : ''}</span>
        </span>
        {detail && <span className={cn('min-w-0 truncate text-sm leading-5 text-ink-50', live && 'tabular')} aria-live={live ? 'off' : undefined}>{detail}</span>}
      </span>
    </div>
    <AnimatePresence initial={false}>
      {open && jobs.length > 0 && (
        <motion.div key="jobs" className="overflow-hidden" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.3, ease: EASE }}>
          <ol className="mb-2 ml-[30px] flex flex-col gap-2 rounded-lg border border-line-soft bg-paper-raised/40 px-3 py-2.5" aria-label={`Inside: ${title}`}>
            {jobs.map((job, n) => (
              <SubRow key={job.label} index={n + 1} job={job} />
            ))}
          </ol>
        </motion.div>
      )}
    </AnimatePresence>
    </motion.li>
  )
}
