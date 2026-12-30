import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import { ArrowUp, Building2, ChevronDown, Cloud, Cpu, Lock, MonitorSmartphone, Square } from 'lucide-react'
import { api } from '@/lib/api'
import { useExtras } from '@/lib/extras'
import { searchesItself } from '@/lib/webSearch'
import { refreshNetwork, useExplaining } from '@/lib/networkSecurity'
import { selectCompanyModelName, useStore } from '@/lib/store'
import { isChatResource, resourceForModel, resourceModels, type Conversation, type LinkedResource } from '@/lib/types'
import { cn } from '@/lib/cn'
import { RESOURCE_LOGO } from '@/assets/icons'
import { messageLimitWords, modelLabel, sizeBlurb, sizeWord } from '@/lib/words'
import { STARTERS } from '@/data/stack'
import { Button } from '@/components/ui/button'
import { Callout } from '@/components/ui/feedback'
import { Kbd } from '@/components/ui/layout'
import { Menu, MenuContent, MenuItem, MenuLabel, MenuRadioGroup, MenuRadioItem, MenuSeparator, MenuTrigger, Tooltip } from '@/components/ui/overlays'
import { MoveToCompanyDialog, MoveToResourceDialog } from './ChatDialogs'
import { ResourceRefusal } from './ResourceRefusal'
import { MaskFailed, MaskLine, MaskUnderlay, useTypingMask } from './masking/TypingMask'
import { KnowledgeButton, KnowledgeChips } from './KnowledgePicker'
import { SearchLine, SearchSwitch } from './search/SearchSwitch'
import { documentNamedIn, useChosenDocuments, useKnowledgeUse } from './knowledgeUse'
import { lowerFirst } from './Starters'
import { useDictation } from '@/features/voice/useDictation'
import { AutoHeight, FromVoiceNote, MicButton, VoicePanel } from '@/features/voice/VoicePanel'
import { RecordingButton, RecordingPanel } from '@/features/voice/RecordingPanel'
import { useRecording } from '@/features/voice/useRecording'
import { AddFilesButton, FileChips, pasteFiles, useFileDrop } from '@/features/attachments/Files'
import { useConversationFiles } from '@/features/attachments/store'
import { CreateDocumentButton, PICK_WORDS } from '@/features/documents/Menus'
import { askForDocument, stopDocument, useDocuments } from '@/features/documents/store'

/** Text another screen handed over through router state, for example Home's ask box when a message could not be sent. */
function handedOverText(state: unknown): string | null {
  if (!state || typeof state !== 'object') return null
  const value = (state as { draftText?: unknown }).draftText
  return typeof value === 'string' && value.trim() ? value : null
}

export function Composer({ conversation, disabled }: { conversation: Conversation; disabled?: boolean }) {
  const [text, setText] = useState('')
  const [tooLong, setTooLong] = useState(false)
  const [moveOpen, setMoveOpen] = useState(false)
  // The linked resource the person picked to move to (asks first); null: no dialog.
  const [moveTo, setMoveTo] = useState<LinkedResource | null>(null)
  /** The starter whose example is in the box. The "sample text" line shows while the text is still exactly that example. */
  const [sampleId, setSampleId] = useState<string | null>(null)
  /** The words in the box came from speaking. The note above the box shows until they are sent or cleared. */
  const [fromVoice, setFromVoice] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)
  /** The underlines behind the box scroll with it. */
  const underlay = useRef<HTMLDivElement>(null)
  /** The last send could not be checked for private details, so nothing was sent. */
  const [maskFailed, setMaskFailed] = useState(false)
  /** A range to select once the starter text is in the box, so typing replaces the first blank. */
  const selectAfterFill = useRef<[number, number] | null>(null)
  /** After an example is filled in, show its first line, not its last. */
  const showStartAfterFill = useRef(false)
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const draftId = params.get('draft')
  const wantsExample = params.get('example') === '1'
  const handedText = handedOverText(location.state)
  const generation = useStore((s) => s.generation)
  const installed = useStore((s) => s.installedModels)
  const companyFlag = useStore((s) => s.health.company.enabled)
  const company = useStore((s) => s.health.company)
  const pendingText = useStore((s) => s.continueLocally?.pending_text ?? s.modelChoice?.pending_text)
  // Documents as output: a plan being made or a document being written holds the box too (F5).
  const docRunning = useDocuments((s) => !!s.running[conversation.id])
  const docPlanning = useDocuments((s) => s.planning[conversation.id]?.phase ?? null)
  const pick = useDocuments((s) => s.pick[conversation.id] ?? null)
  const docBusy = docRunning || !!docPlanning
  const busy = (!!generation && generation.conversation_id === conversation.id) || docBusy
  const otherBusy = !!generation && generation.conversation_id !== conversation.id
  // A Network security explanation holds the AI model too: sending waits for it.
  const explaining = useExplaining()
  const waiting = otherBusy || explaining
  const waitingWords = otherBusy ? 'Another conversation is still being answered' : 'AIOS is explaining a Network security finding'
  // Cloud AI models linked on the Resources page: offered next to the Company server.
  const all = useExtras((s) => s.linkedResources)
  const linked = useMemo(() => all.filter(isChatResource), [all])
  const isResource = conversation.current_provider === 'resource'
  // The one this conversation is on (its model), else the first linked.
  const resource = (isResource ? resourceForModel(linked, conversation.model_id) : undefined) ?? linked[0]
  const resourceName = resource?.name ?? 'Linked AI model'
  const resourceModel = resource ? resourceModels(resource).find((m) => m.id === conversation.model_id) : undefined
  // Company or a linked resource: the answer comes from outside this computer.
  const isCompany = conversation.current_provider === 'company' || isResource
  // The company server gets no documents or files (Document masking R17). A linked AI model gets
  // parts of them, masked, once Allow once named them.
  const documentsStay = conversation.current_provider === 'company'
  const currentModel = installed.find((m) => m.id === conversation.model_id)
  // A local message too long for the model (413 message_too_large) says how much it takes.
  const limitWords = currentModel ? messageLimitWords(currentModel.context_length) : 0
  const companyModel = useStore(selectCompanyModelName)
  const currentLabel = isResource
    ? `${resourceName} · ${resourceModel?.name ?? conversation.model_id ?? 'cloud'}`
    : isCompany
      ? `Company server · ${companyModel}`
      : currentModel
        ? modelLabel(currentModel)
        : 'Choose an AI model'
  // "Standard": left out where the box is narrow, so the model's own name is still read.
  const tierWord = !isResource && !isCompany && currentModel ? sizeWord(currentModel.tier) : null

  // Documents from My secure knowledge this conversation is using. This is kept in the interface only:
  // nothing is added to the message text. Once a message is in the conversation, the names are noted against it.
  const { chosen: chosenDocs } = useChosenDocuments(conversation.id)
  /** The message on its way out and the documents it was asked with, until it appears in the conversation. */
  const sending = useRef<{ text: string; names: string[] } | null>(null)
  const lastUserMessageId = useStore((s) => {
    for (let i = s.messages.length - 1; i >= 0; i--) {
      const m = s.messages[i]
      if (m.conversation_id === conversation.id && m.role === 'user') return m.id
    }
    return null
  })
  // This also covers a message a dialog held back and sent a moment later.
  useEffect(() => {
    const out = sending.current
    if (!out || !lastUserMessageId) return
    const message = useStore.getState().messages.find((m) => m.id === lastUserMessageId)
    if (!message || message.content !== out.text) return
    sending.current = null
    // Sent after a dialog held it back (carried on here): the box no longer holds it.
    setText((now) => (now === out.text ? '' : now))
    useKnowledgeUse.getState().recordSent(message.id, out.names)
  }, [lastUserMessageId, conversation.id])

  // Keep text the user tried to send if a dialog interrupted it.
  useEffect(() => {
    if (pendingText && !text) setText(pendingText)

  }, [pendingText])

  // After the AI model or where the conversation runs changes, the last question goes back in the
  // box, ready to send to the new model. It is never sent by itself, and text being typed (or held
  // back by a dialog) stays. Opening a conversation fills nothing.
  const runsOn = `${conversation.id}|${conversation.current_provider}|${conversation.model_id ?? ''}`
  const ranOn = useRef(runsOn)
  useEffect(() => {
    const before = ranOn.current
    ranOn.current = runsOn
    if (before === runsOn || !before.startsWith(`${conversation.id}|`)) return
    // A message on its way out (Move back and send) is not offered again.
    if (sending.current || useStore.getState().generation?.conversation_id === conversation.id) return
    const { messages } = useStore.getState()
    let last: string | undefined
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i]
      if (m.conversation_id === conversation.id && m.role === 'user') {
        last = m.content
        break
      }
    }
    if (!last) return
    const question = last
    setText((now) => {
      if (now.trim()) return now
      // Focus the box with the cursor at the end, ready for one press (the effect on text does it).
      selectAfterFill.current = [question.length, question.length]
      showStartAfterFill.current = false
      return question
    })
  }, [runsOn, conversation.id])

  // Text arrives ready to edit in two ways, and is never sent automatically:
  //   router state { draftText } from Home's ask box, which wins when both are present;
  //   ?draft=<id> for a starter with blanks to fill, or ?draft=<id>&example=1 for its full example.
  // Either is used once, then dropped from the address so it cannot fill the box a second time.
  useEffect(() => {
    if (!draftId && !handedText) return
    if (handedText) {
      selectAfterFill.current = [handedText.length, handedText.length]
      showStartAfterFill.current = false
      setText(handedText)
      setSampleId(null)
      setTooLong(false)
      // "Ask about this document" in My secure knowledge names the document: have it chosen already.
      const named = documentNamedIn(handedText, useExtras.getState().knowledge)
      if (named) {
        const now = useKnowledgeUse.getState().chosen[conversation.id] ?? []
        if (!now.includes(named.id)) useKnowledgeUse.getState().setChosen(conversation.id, [...now, named.id])
      }
    } else {
      const starter = STARTERS.find((x) => x.id === draftId)
      if (starter && wantsExample) {
        // The whole request is there: the cursor waits at the end and Enter sends it.
        selectAfterFill.current = [starter.example.length, starter.example.length]
        showStartAfterFill.current = true
        setText(starter.example)
        setSampleId(starter.id)
        setTooLong(false)
      } else if (starter) {
        const blank = /\[[^\]]+\]/.exec(starter.prompt)
        selectAfterFill.current = blank ? [blank.index, blank.index + blank[0].length] : [starter.prompt.length, starter.prompt.length]
        showStartAfterFill.current = false
        setText(starter.prompt)
        setSampleId(null)
        setTooLong(false)
      }
    }
    ref.current?.focus()
    const next = new URLSearchParams(params)
    next.delete('draft')
    next.delete('example')
    const search = next.toString()
    navigate({ pathname: location.pathname, search: search ? `?${search}` : '' }, { replace: true, state: null })

  }, [draftId, wantsExample, handedText])

  // Auto-grow up to ~8 lines.
  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = '0px'
    el.style.height = `${Math.min(el.scrollHeight, 8 * 24 + 16)}px`
    const range = selectAfterFill.current
    if (range && text.length >= range[1]) {
      selectAfterFill.current = null
      el.focus()
      el.setSelectionRange(range[0], range[1])
      if (showStartAfterFill.current) {
        showStartAfterFill.current = false
        el.scrollTop = 0
      }
    }
  }, [text])

  useEffect(() => {
    ref.current?.focus()
  }, [conversation.id])

  // Speaking instead of typing. What was heard joins whatever is already in the box, and is never sent by itself.
  const textNow = useRef(text)
  useEffect(() => {
    textNow.current = text
  }, [text])
  const dictation = useDictation((heard) => {
    const before = textNow.current.replace(/\s+$/, '')
    const next = before ? `${before} ${heard}` : heard
    selectAfterFill.current = [next.length, next.length]
    showStartAfterFill.current = false
    setText(next)
    setSampleId(null)
    setTooLong(false)
    setFromVoice(true)
  })
  // A recording turned into text (the Voice notes skill, while it is on). The text goes below
  // what is in the box, and is never sent by itself. It keeps going if the person leaves.
  const voiceNotesOn = useExtras((s) => s.installedSkills.some((k) => k.id === 'voice' && k.enabled))
  const recordingTarget = useMemo(() => ({ conversation_id: conversation.id, project_id: conversation.project_id }), [conversation.id, conversation.project_id])
  const recording = useRecording((written) => {
    const before = textNow.current.replace(/\s+$/, '')
    const next = before ? `${before}\n\n${written}` : written
    selectAfterFill.current = [next.length, next.length]
    showStartAfterFill.current = false
    setText(next)
    setSampleId(null)
    setTooLong(false)
  }, recordingTarget)
  const transcribing = recording.phase !== 'idle'
  const speaking = dictation.phase !== 'idle' || transcribing

  // Private details AIOS will hide from a cloud model, found as the person types (on this computer).
  const typingMask = useTypingMask(conversation.id, text, isResource && !disabled && !speaking)

  // Files in a conversation v1.0: the conversation's files, a drop anywhere on it (F2), and a
  // question that waits for a file still Reading (C1).
  const chatFiles = useConversationFiles(conversation.id)
  const filesReading = chatFiles.filter((f) => f.status === 'reading')
  const [sendWhenRead, setSendWhenRead] = useState(false)
  const dropping = useFileDrop(conversation.id, !disabled && !documentsStay)

  /** ``review``: open the question on Review (the line under the box). */
  const send = async (review = false) => {
    if (!text.trim() || busy || waiting || disabled || searchStage) return
    // C1: a file still Reading. Send waits, and the line under the box names it.
    if (filesReading.length) {
      setSendWhenRead(true)
      return
    }
    setSendWhenRead(false)
    setMaskFailed(false)
    const sent = text
    const chosenMode = (useKnowledgeUse.getState().mode[conversation.id] ?? 'auto') === 'chosen'
    const names = documentsStay || !chosenMode ? [] : chosenDocs.map((d) => d.name)
    sending.current = names.length ? { text: sent.trim(), names } : null
    // The box empties as soon as the message goes, as in other chat apps: the question shows in
    // the conversation, not twice. It also means a second Enter has nothing to send again.
    setText('')
    setFromVoice(false)
    setSampleId(null)
    setTooLong(false)
    // Use my knowledge: Auto lets AIOS find the documents; Chosen files sends the chosen documents'
    // text with the question. Company never gets them (they stay on this computer).
    const mode = useKnowledgeUse.getState().mode[conversation.id] ?? 'auto'
    const ids = documentsStay || mode !== 'chosen' ? [] : chosenDocs.map((d) => d.id)
    // Files in a conversation (F5, B10): the files that are Ready go with every question. The
    // company server gets none of their text; a linked AI model only what Allow once showed.
    const fileIds = chatFiles.filter((f) => f.status === 'ready').map((f) => f.id)
    // Documents as output (B7, F3, F10): a request for a document gets a plan; a change to one is
    // written as a new version. Anything else is sent as before.
    if (!review) {
      const asked = await askForDocument(conversation, sent, {
        ...(ids.length ? { knowledge_ids: ids } : {}),
        knowledge_mode: mode,
        ...(fileIds.length ? { attachment_ids: fileIds } : {}),
      })
      if (asked.handled) {
        sending.current = null
        if (!asked.ok && asked.keepText) setText((now) => (now ? now : sent))
        return
      }
      // No file wanted after all: sent as any other message, noted again with its documents.
      sending.current = names.length ? { text: sent.trim(), names } : null
    }
    const result = await api.conversations.send(conversation.id, sent, ids, review, mode, fileIds)
    if (result.ok) return
    // Not sent: the text comes back so nothing is lost, unless the person already typed something new.
    setText((now) => (now ? now : sent))
    if (result.reason === 'too_large') {
      // The reason carries figures; people get the fix instead.
      sending.current = null
      setTooLong(true)
    } else if (result.reason === 'company_unreachable' || result.reason === 'model_missing') {
      // A dialog takes over; the text is back in the box, and the chosen documents stay.
    } else if (result.reason === 'masking_failed') {
      // Nothing left this computer: the message stays in the box, with no "send anyway".
      sending.current = null
      setMaskFailed(true)
    } else if (result.reason === 'busy') {
      // Something else took the AI model first (an explanation started a moment ago): the line under
      // the box says so once the state is fetched.
      sending.current = null
      void refreshNetwork()
    } else if (result.reason === 'no_model') {
      sending.current = null
      navigate('/models')
    } else {
      sending.current = null
    }
  }

  // C1: once the files are read (or a Reading chip is removed), the waiting question goes.
  const readingCount = filesReading.length
  const sendRef = useRef(send)
  sendRef.current = send
  useEffect(() => {
    if (sendWhenRead && readingCount === 0) void sendRef.current()
  }, [sendWhenRead, readingCount])

  const searchStage = useStore((st) => (st.webSearch?.conversation_id === conversation.id ? st.webSearch.stage : null))
  const allowWebSearch = useStore((st) => st.settings.allow_web_search !== false)
  const perplexity = useExtras((st) => searchesItself(conversation, st.linkedResources))
  const searchLine = searchStage || !allowWebSearch || conversation.web_search || perplexity ? <SearchLine conversation={conversation} /> : null
  const sample = sampleId ? STARTERS.find((x) => x.id === sampleId && x.example === text) : undefined
  const canSend = !!text.trim() && !busy && !waiting && !disabled && !searchStage
  const placeholder = disabled ? 'This project is archived' : pick ? PICK_WORDS[pick].placeholder : isResource ? `Write a message for ${resourceName}` : isCompany ? 'Write a message for the company server' : currentModel ? 'Ask a question, or paste text to work on' : 'Choose an AI model to start'

  return (
    // The gutter matches the scrolling thread above, so the box and the messages share one centre line.
    <div className="scroll-stable shrink-0 overflow-y-hidden border-t border-line-soft bg-white px-5 pb-4 pt-3">
      {/* Beside an open document the box is narrow: labels shorten by the box's own width. */}
      <div className="@container mx-auto max-w-[760px]">
        <ResourceRefusal conversation={conversation} resourceId={resource?.id} resourceName={resourceName} />
        {maskFailed && isResource && (
          <MaskFailed
            onRetry={() => void send()}
            onLocal={async () => {
              setMaskFailed(false)
              if (await api.conversations.moveBack(conversation.id)) void send()
            }}
          />
        )}
        {tooLong && (
          <Callout tone="deny" compact className="mb-3" title="That message is too long.">
            {limitWords > 0 && `This AI model takes up to about ${limitWords.toLocaleString('en-GB')} words at a time. `}
            Try sending it in two parts.
          </Callout>
        )}
        <div
          className={cn(
            'rounded-xl border bg-paper-raised shadow-[0_1px_2px_rgba(22,33,27,0.04)] transition-[border-color,box-shadow,background-color] duration-(--duration-micro) ease-(--ease-out)',
            disabled ? 'border-line opacity-60' : 'border-line-strong focus-within:border-green focus-within:bg-white focus-within:shadow-[0_0_0_3px_rgba(30,95,70,0.12),0_1px_2px_rgba(22,33,27,0.04)]',
          )}
        >
          {sample && (
            <div className="flex items-center gap-2 border-b border-dashed border-line px-4 py-1.5 text-xs text-ink-50">
              <span className="inline-flex h-5 shrink-0 items-center rounded-sm border border-dashed border-line-strong px-1.5 text-2xs font-medium">Example</span>
              <span className="min-w-0 flex-1 truncate">
                Sample text: {lowerFirst(sample.exampleLabel)}. Edit it or replace it with your own, then press Enter.
              </span>
              <button
                type="button"
                onClick={() => {
                  setText('')
                  setSampleId(null)
                  ref.current?.focus()
                }}
                className="shrink-0 rounded-sm px-1 font-medium text-ink-soft transition-colors duration-(--duration-micro) hover:text-ink"
              >
                Clear
              </button>
            </div>
          )}
          {fromVoice && !sample && !speaking && text.trim() && (
            <FromVoiceNote
              onClear={() => {
                setText('')
                setFromVoice(false)
                ref.current?.focus()
              }}
            />
          )}
          {!disabled && <FileChips conversationId={conversation.id} />}
          {/* Shown on another model too (Security levels F7, C8): a chosen document that may not go
              there says it stays on this computer, and Answer on this computer is offered. */}
          {!disabled && <KnowledgeChips conversationId={conversation.id} />}
          <AutoHeight>
            {dictation.phase !== 'idle' && <VoicePanel dictation={dictation} className="animate-fade" />}
            {transcribing && <RecordingPanel job={recording} className="animate-fade" />}
            <div className={speaking ? 'hidden' : undefined}>
              <div className="relative">
              {isResource && <MaskUnderlay preview={maskFailed ? null : typingMask} text={text} scrollRef={underlay} />}
              <textarea
                ref={ref}
                value={text}
                onScroll={(e) => {
                  if (underlay.current) underlay.current.scrollTop = e.currentTarget.scrollTop
                }}
                onChange={(e) => {
                  setText(e.target.value)
                  if (maskFailed) setMaskFailed(false)
                  if (tooLong) setTooLong(false)
                  if (!e.target.value.trim()) setFromVoice(false)
                }}
                onPaste={(e) => {
                  // A pasted file is added like a dropped one (F2); pasted text stays text.
                  if (!documentsStay && pasteFiles(conversation.id, e.clipboardData)) e.preventDefault()
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault()
                    send()
                  }
                }}
                placeholder={placeholder}
                disabled={disabled}
                rows={1}
                aria-label="Message"
                className="relative block w-full resize-none bg-transparent px-4 pt-3 pb-1 text-md leading-6 text-ink placeholder:text-ink-50 focus:outline-none disabled:cursor-not-allowed"
              />
              </div>
              {isResource && text.trim() && <MaskLine preview={typingMask} failed={maskFailed} target={resourceName} onReview={() => void send(true)} />}
              <div className="flex items-center justify-between gap-2 px-2 pb-2">
                <div className="flex min-w-0 items-center gap-1">
                  {/* Files in a conversation (F1): Add files, or From My secure knowledge */}
                  <AddFilesButton
                    conversationId={conversation.id}
                    disabled={disabled}
                    onCompanyServer={documentsStay}
                    onMoveHere={() => void api.conversations.moveBack(conversation.id)}
                  />
                  {/* Documents from My secure knowledge to ask with */}
                  <KnowledgeButton conversationId={conversation.id} disabled={disabled} onCompanyServer={documentsStay} />

                  <span className="h-4 w-px shrink-0 bg-line-soft" />

                  {/* AI model */}
                  <Menu>
                    {/* The trigger itself is disabled too: the menu opens on pointer down, which a disabled button still receives. */}
                    <MenuTrigger asChild disabled={isCompany || busy || disabled}>
                      <button className="inline-flex h-7 min-w-0 max-w-64 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-ink-soft transition-colors hover:bg-ink-6 hover:text-ink disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:bg-transparent disabled:hover:text-ink-soft" disabled={isCompany || busy || disabled} aria-label={`AI model for this conversation: ${currentLabel}`}>
                        <Cpu className="size-3.5 shrink-0" />
                        <span className="truncate">
                          {tierWord && <span className="hidden @[560px]:inline">{tierWord} · </span>}
                          {tierWord ? currentModel?.name : currentLabel}
                        </span>
                        {!isCompany && <ChevronDown className="size-3 shrink-0 text-ink-50" />}
                      </button>
                    </MenuTrigger>
                    <MenuContent align="start" className="w-80">
                      <MenuLabel>AI model for this conversation</MenuLabel>
                      <MenuRadioGroup value={conversation.model_id ?? ''} onValueChange={(v) => api.conversations.setModel(conversation.id, v)}>
                        {installed.map((m) => (
                          <MenuRadioItem key={m.id} value={m.id}>
                            <span className="flex flex-col gap-0.5">
                              <span>{modelLabel(m)}</span>
                              <span className="text-xs leading-4.5 text-ink-50">{sizeBlurb(m.tier)}</span>
                            </span>
                          </MenuRadioItem>
                        ))}
                      </MenuRadioGroup>
                      <p className="px-2 pb-1.5 pt-1 text-2xs leading-4 text-ink-50">Takes effect on your next message.</p>
                      <MenuSeparator />
                      <MenuItem onSelect={() => navigate('/models')}>See all AI models</MenuItem>
                    </MenuContent>
                  </Menu>

                  <span className="h-4 w-px shrink-0 bg-line-soft" />

                  {/* Where it runs. A choice while the Company server (lab builds) or a linked resource is there; otherwise it is a statement. */}
                  {companyFlag || resource || isCompany ? (
                    <Menu>
                      <MenuTrigger asChild disabled={busy || disabled}>
                        <button className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-ink-soft transition-colors hover:bg-ink-6 hover:text-ink disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:bg-transparent disabled:hover:text-ink-soft" disabled={busy || disabled} aria-label={`Where this conversation runs: ${isResource ? resourceName : isCompany ? 'Company server' : 'This computer'}`}>
                          {isResource ? <ResourceLogo id={resource?.id} /> : isCompany ? <Building2 className="size-3.5" /> : <MonitorSmartphone className="size-3.5" />}
                          <span>{isResource ? resourceName : isCompany ? 'Company server' : 'This computer'}</span>
                          <ChevronDown className="size-3 text-ink-50" />
                        </button>
                      </MenuTrigger>
                      <MenuContent align="start" className="w-80">
                        <MenuLabel>Where this conversation runs</MenuLabel>
                        {isCompany && (
                          <MenuItem icon={<MonitorSmartphone />} onSelect={() => api.conversations.setProvider(conversation.id, 'local', true)}>
                            <span className="flex flex-col">
                              <span>Move back to this computer</span>
                              <span className="text-xs text-ink-50">Never asks. Nothing is sent.</span>
                            </span>
                          </MenuItem>
                        )}
                        {companyFlag && conversation.current_provider !== 'company' && (
                          <MenuItem icon={<Building2 />} onSelect={() => setMoveOpen(true)} disabled={!company.reachable}>
                            <span className="flex flex-col">
                              <span>Move to the company server…</span>
                              <span className="text-xs text-ink-50">{company.reachable ? 'Asks first. The conversation so far is sent there.' : 'The company server cannot be reached right now.'}</span>
                            </span>
                          </MenuItem>
                        )}
                        {linked
                          .filter((r) => !(isResource && r.id === resource?.id && resourceModels(r).length < 2))
                          .map((r) => {
                            const here = isResource && r.id === resource?.id
                            const count = resourceModels(r).length
                            return (
                              <MenuItem key={r.id} icon={<ResourceLogo id={r.id} />} onSelect={() => setMoveTo(r)}>
                                <span className="flex flex-col">
                                  <span>{here ? `Use another ${r.name ?? r.id} model…` : `Move to ${r.name ?? r.id}…`}</span>
                                  <span className="text-xs text-ink-50">
                                    {count > 1 ? `Pick one of its ${count} models. ` : 'Linked on Add resources to my AI. '}
                                    Asks first. The conversation so far is sent there.
                                  </span>
                                </span>
                              </MenuItem>
                            )
                          })}
                      </MenuContent>
                    </Menu>
                  ) : (
                    <Tooltip content="This conversation runs on this computer. Nothing leaves this computer unless you say so.">
                      <span className="inline-flex h-7 shrink-0 items-center gap-1.5 whitespace-nowrap px-2 text-xs text-ink-50">
                        <Lock className="size-3 shrink-0" />
                        {conversation.web_search ? 'Runs on this computer' : 'Stays on this computer'}
                      </span>
                    </Tooltip>
                  )}
                </div>

                <div className="flex items-center gap-1.5">
                  {!busy && (voiceNotesOn || transcribing) && <RecordingButton job={recording} disabled={disabled || dictation.phase !== 'idle'} />}
                  {!busy && <MicButton onClick={dictation.start} disabled={disabled || transcribing} />}
                  {busy ? (
                    <Button size="sm" variant="secondary" leading={<Square className="size-3 fill-current" />} onClick={() => (docBusy ? void stopDocument(conversation.id) : api.conversations.stop())}>
                      Stop
                    </Button>
                  ) : (
                    <Tooltip content={waiting ? waitingWords : 'Send (Enter)'}>
                      <button
                        onClick={() => void send()}
                        disabled={!canSend}
                        aria-label="Send message"
                        className="inline-flex size-8 items-center justify-center rounded-md bg-green text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_1px_2px_rgba(22,33,27,0.18)] transition-[background-color,color,box-shadow,transform] duration-(--duration-micro) ease-(--ease-out) hover:bg-green-deep active:translate-y-px active:bg-green-dark disabled:cursor-not-allowed disabled:bg-ink-6 disabled:text-ink-50 disabled:shadow-none disabled:active:translate-y-0"
                      >
                        <ArrowUp className="size-4" strokeWidth={2.5} />
                      </button>
                    </Tooltip>
                  )}
                </div>
              </div>
            </div>
          </AutoHeight>
        </div>
        {/* One line under the box: what the keys do, or why sending is not possible right now. The line about documents is always there. */}
        <div className="mt-2 flex min-h-5 items-center justify-between gap-4 px-1 text-2xs text-ink-50">
          <span className="hidden min-w-0 flex-wrap items-center gap-1.5 sm:flex @[560px]:shrink-0 @[560px]:flex-nowrap @[560px]:whitespace-nowrap">
            <SearchSwitch conversation={conversation} disabled={disabled || busy} />
            {/* Create a document (F3): a kind for the next message. */}
            <CreateDocumentButton conversationId={conversation.id} disabled={disabled || busy} />
            {sendWhenRead && filesReading.length ? (
              <span role="status">
                Send waits: AIOS is still reading {filesReading.map((f) => f.name).join(', ')}.
              </span>
            ) : dropping ? (
              <span role="status">Drop the files to add them to this conversation. They are read on this computer.</span>
            ) : searchLine ? (
              searchLine
            ) : disabled ? (
              'Restore the project to carry on here.'
            ) : docPlanning === 'starting' ? (
              'Starting up. Stop cancels the document.'
            ) : docBusy ? (
              'Writing a document. Stop keeps what is finished.'
            ) : busy ? (
              'Answering. Stop ends it early and keeps what is written so far.'
            ) : waiting ? (
              `${waitingWords}. You can send here when it finishes.`
            ) : (
              <span className="hidden items-center gap-1.5 @[560px]:flex">
                <Kbd>Enter</Kbd> to send
                <span className="mx-1" aria-hidden>
                  ·
                </span>
                <Kbd>Shift</Kbd>
                <Kbd>Enter</Kbd> for a new line
              </span>
            )}
          </span>
          <span className="hidden min-w-0 truncate @[560px]:block sm:text-right">
            Add documents in{' '}
            <Link to="/knowledge" className="rounded-xs font-medium text-ink-soft underline decoration-line-strong underline-offset-2 transition-colors duration-(--duration-micro) hover:text-green hover:decoration-green">
              My secure knowledge
            </Link>
          </span>
        </div>
      </div>
      <MoveToCompanyDialog open={moveOpen} onOpenChange={setMoveOpen} conversation={conversation} />
      {moveTo && <MoveToResourceDialog open onOpenChange={(o) => !o && setMoveTo(null)} conversation={conversation} resource={moveTo} />}
    </div>
  )
}

/** A linked resource's own logo (Claude, ChatGPT, ...), else a cloud. */
function ResourceLogo({ id }: { id: string | undefined }) {
  const src = id ? RESOURCE_LOGO[id] : undefined
  return src ? <img src={src} alt="" aria-hidden className="size-3.5 shrink-0" /> : <Cloud className="size-3.5" />
}
