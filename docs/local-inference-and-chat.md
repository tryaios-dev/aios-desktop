# Local inference, prompting and chat: rules for changes

Owner: rssndr. Written against `main` at 04b44e4 (29 December 2026) and the llama.cpp build AIOS
ships (b12111, `build/engines/llama/manifest.json`).

## Touching inference or chat? Read this first

**Does this apply to you?** Yes, if your change sends text to the local model, changes what is in the
prompt, or starts, stops or configures the engine. That means anything in `aios_backend/engine/`,
`local.py`, `apps/chat/`, `digests.py`, `checks.py`, skills, web search notes, the model catalogue
or `apps/models/fit.py`.

**Why it matters.** On a small computer the local model reads about 25 to 80 tokens a second, so
reading a long conversation again takes minutes. The engine only rereads from the first token that
changed. A mistake here makes every message slow for every user, and no test fails.

| | Don't | Do instead | Where |
| --- | --- | --- | --- |
| 1 | Put anything in the system message that changes between messages: dates, times, counters, ids, per-question notes | Put per-question content (documents, web results, file text, one-off rules) in the user message, in front of the question | `_new_exchange`, `_ask_with_documents` |
| 2 | Drop old messages one at a time as the chat grows | Let them leave only through a summary, made in the background at three quarters of the budget | `_fit_history`, `refresh_summary` |
| 3 | Send a background request (title, summary, digest, check) straight to the engine, or send work for the question before its answer has begun | Wrap background work in `giving_way`, so it waits for and is stopped by the person's answer and keeps nothing; put work for the question inside `generations.first()` or after `_begin` | `runtime.giving_way`, `Generations.first`, `_begin` |
| 4 | Load a model, or use a cloud model, for background work | Run it only if the local model is already loaded; otherwise skip it and try later | `_title_later` |
| 5 | Add prompt text without counting it | Count and reserve it before the history is fitted; cap inputs and outputs | `reserve` in `_fit_history` |
| 6 | Change or add a llama-server flag, or rely on llama.cpp defaults | Flags only through `size_flags` and IPC-31, with measurements on the CPU and Vulkan builds | `engine/launcher.py` |
| 7 | Write a prompt and test it once in English | Instruction after the content; no example outputs; name the language; test on Light and Standard in two languages | `apps/chat/titles.py` shows how |

**Before you open the pull request**

- On the CPU build, in a conversation of at least 4,000 tokens, send two messages with the local
  model. The second one should start answering in a few seconds, not tens of seconds. If it
  doesn't, the start of the prompt changed.
- If you touched engine flags, prompts or what goes into the prompt, add a before/after
  measurement (section 4): reading and writing speed, and time to the next message.
- Answer the checklist in section 5 and request a review from rssndr.

Ask first if you're not sure. A five-minute question costs less than a slow release.

## 1. Why this matters

On the computers AIOS is built for, the local model reads a prompt slowly. Light on a 4-core
machine reads about 80 tokens a second with an empty conversation and about 25 a second once
12,000 tokens are in it (f16 cache, measured at b12111; pull request #63). A full 16k-token
conversation read from the start takes minutes.

The engine avoids most of that work by keeping what it has already read: when a new prompt starts
with the same tokens as the last one, only the new part is read. Anything that changes an earlier
part of the prompt makes the engine read everything after that point again.

So one careless change (a date in the system message, a note added on some turns and not others, a
background request at the wrong moment) can cost every user minutes on every message. Nothing
breaks and no test fails: it is just slow. These rules exist to prevent that.

## 2. How a local answer is made today

1. **Engine.** One llama-server process with exactly the flags in IPC-31
   (`contracts/process-ipc/v1/spec.md`), built in `launcher.size_flags`: 16k context, one slot
   (`-np 1`), flash attention, cache type f16 on the CPU build and q8_0 on the Vulkan build, a
   1 GiB saved-prompt cache in memory (`--cache-ram 1024`), and on Vulkan a step size (`-b`/`-ub`)
   of 512, 2048 or 4096 chosen per model and computer by `fit.step_size`. The manager starts it on
   the first request and stops it after 5 minutes without one (`IDLE_UNLOAD_S`).
2. **The prompt** (`apps/chat/service.py`, `_new_exchange` and `_fit_history`):
   - One system message: the local system prompt (`local.SYSTEM_PROMPT`), then the skills that are
     on, the "web search is off" note when it applies, and the latest summary of the earlier part
     of the conversation.
   - The messages after that summary, newest first while they fit the budget.
   - The question, with anything that belongs to this question only in front of it: web results,
     file and document passages, and the rules for answering from documents
     (`_ask_with_documents`).
3. **Before the answer**, work for this question (the search words, the document plan) runs inside
   `generations.first()` or after `_begin`, so background work has already given way.
4. **After the answer**, in the background: the summary is refreshed when it is due
   (`refresh_summary`), and the title is written by the local model if it is already running
   (`_title_later`). Both give way to the person's next message (`runtime.giving_way`).
5. **Long conversations.** When the messages after the summary take more than three quarters of
   the budget, everything but the newest quarter is summarised (oldest part first, in rounds if it
   does not fit at once). If the background summary gave way and is still due when the next
   question arrives, it is made first and the answer shows as preparing (`_summary_first`).

Budget: `context_budget = context length − MAX_ANSWER_TOKENS (1500) − SYSTEM_PROMPT_TOKENS (220)`.

## 3. Rules

Each rule says what to do and why. Where a rule was decided by a measurement, the measurement is
named so it can be repeated.

### R1. Keep the start of the prompt the same from one message to the next

- The system message may hold only what stays the same for the whole conversation: the system
  prompt, the skills that are on, the web-search-off note, the summary.
- Anything that belongs to one question goes in the user message, in front of the question:
  document rules and passages, file text, web results, one-off instructions. Measured 18 December
  2026 on Light and Standard: moving the document rules into the question removed two full
  rereads per document question and did not make answers worse (Standard cited its passages 10
  times in 10, against 3 in 10 from the system message).
- Never put anything in the system message that changes on its own: the date or time, counters,
  random ids, the number of messages, "last updated", the list of open documents.
- A change the person makes (turning a skill on, turning web search off) may change the start
  once. That is acceptable: it happens rarely and the person caused it.
- Never drop old messages one at a time as the conversation grows. A window that slides on every
  message moves the start of the prompt every time, and the whole conversation is read again on
  every message. Old messages leave only through a summary (R2).

### R2. Summaries change the start: make them rarely, ahead of time, and completely

- A new summary replaces old messages, so the next prompt is read in full once. That is the price
  of a long conversation; pay it as seldom as possible: at the three-quarter mark, keeping the
  newest quarter, so the next one is half a budget away.
- Make it after an answer, in the background, so the person does not wait for it. If it gave way
  and is due when the next question arrives, make it first and show the answer as preparing. Never
  answer with old messages left out and nothing covering them.
- Read the oldest part first, with the previous summary in full. The start of a conversation holds
  who the person is and what they want.
- Keep the summary short (at most 400 tokens, `SUMMARY_MAX_TOKENS`): it is read on every later
  message.

### R3. One request to the local engine at a time; the person's answer always comes first

- The engine has one slot. A background request it is working on makes the person wait.
- Every request to the local model that is not the person's answer (titles, summaries, digests,
  document reading, checks across files, anything new) goes through `runtime.giving_way`: it is not
  sent while an answer is being written, it is stopped when one begins, and nothing from a stopped
  request is kept. Design new background work so it can be stopped at any point and done again
  later.
- Work the person waits for before the answer begins (the search words, the document plan) runs
  inside `generations.first()` or after `chat._begin`. Sent as a plain request before either, it
  races background work for the one slot and the person waits behind a title or a digest. Both
  #62 and the plan step of #68 had to be moved for this reason.
- Do not add a second slot or parallel requests to make background work faster. One slot keeps
  the conversation in the engine's memory; a second slot splits the context between them and can
  push the conversation out.

### R4. Never load a model only for background work

- A title or summary uses the local model only when it is already running (`_title_later` checks
  `loaded_local`). Loading a model costs seconds to minutes and gigabytes of memory, and the
  person did not ask for it.
- Work the person started or turned on is the exception: a check across files (`checks.py`) and
  reading the library in My secure knowledge (`digests.py`) may start the local model chosen in
  Settings, but only after no answer has been written for `QUIET_S` (30 seconds), and they still
  give way (R3). A new kind of background work belongs to the first group unless the person
  explicitly starts it.
- Never send background work to a cloud or company model: that is a request the person did not
  allow.

### R5. Make background requests cheap to read

- When the request is about the conversation the engine already holds, continue that conversation
  and add one instruction at the end (`titles.follow_up`): the engine reads only the instruction.
  Measured at b12111: a title fell from 7.1 s and 388 tokens to 0.96 s and 37 tokens.
- Otherwise send as little as possible and cap it: titles read at most 1,000 characters of the
  first message and answer (`titles.INPUT_CHARS`), a document question at most 2,000 tokens of
  passages (`LOCAL_DOCUMENT_TOKENS`).
- Cap what the model writes, too (`SUMMARY_MAX_TOKENS`, `titles.TITLE_MAX`): writing is also slow
  on a small computer, and a runaway answer holds the engine.

### R6. Count everything you add to the prompt

- Every new part of the prompt is counted with the conversation's token counter and reserved
  before the history is fitted (`reserve` in `_fit_history`), or kept inside
  `SYSTEM_PROMPT_TOKENS` if it is part of the system prompt.
- A prompt that overflows the context is cut by the engine at the start, which is the worst case
  for R1. Never rely on the engine to cut.
- The context length comes from the catalogue entry (16k for every model today). Do not raise it
  without measuring memory and reading speed on the smallest target machine.

### R7. Write prompts for small models

- Put the instruction after the content it applies to, in the person's turn. Small models follow
  an instruction at the end far better than one in the system message.
- Do not give example outputs: a small model copies them (an example title became the title of an
  unrelated conversation, 10 December 2026).
- Name the language when the answer must be in the person's language ("in the language of my
  first message"). Told only "in the language the person wrote in", the small model often answered
  in English (17 December 2026).
- Test every new or changed prompt on Light and Standard, in English and at least one other
  language, three runs each, and say what you ran in the pull request. It passes when every run
  is usable: in the asked language, in the asked form, within its cap, and not copying the prompt.
  One failed run means the prompt is changed and tested again, not that the best run is reported.

### R8. Engine flags are set on purpose and measured

- AIOS sets every sizing flag itself (`launcher.size_flags`). llama.cpp's defaults change between
  versions and suit a server, not a desktop: at b12111 they meant 4 slots and an 8 GiB prompt
  cache, enough to take the memory of an 8 GB computer.
- Only the flags allowed by IPC-31 may be passed. A new flag needs a change to the process-ipc
  contract first, with its review.
- A flag is changed only with measurements on both builds (section 4), and the reason and the
  numbers go in a comment next to the value, like the existing ones.
- Check that a feature works on the Vulkan build and on the CPU build before relying on it. Some
  llama.cpp features are CUDA-only for a while (the MoE expert cache was, as of 22 December 2026).

### R9. Updating the llama.cpp build

A new build can change speed, memory and behaviour without any change in AIOS. Treat it as a
change to every rule above:

1. Read the server, CPU, Vulkan and argument changes since the current build.
2. Check every flag AIOS passes against the new `llama-server --help`, and re-apply the
   `--api-key-stdin` patch (`build/engines/llama/README.md`).
3. Repeat the measurements in section 4 on both builds, before and after, and put the table in the
   pull request.
4. Run the engine tests on Windows (CPU and Vulkan builds) and Linux.

## 4. How to measure

Measure before you change anything listed in R5, R6 or R8, and after.

**Machines.** At least:

- CPU build: a 4-core Windows 11 machine or VM with 8 GB of memory (the smallest target).
- Vulkan build: a computer with an 8 GB graphics card.

**Models.** Light and Standard; Sage too when the change affects models that run partly in system
memory.

**What to report**, as a before/after table:

| Measure | How |
| --- | --- |
| Reading speed | tokens a second with 0, 4k and 12k tokens already in the conversation |
| Writing speed | tokens a second for a 512-token answer |
| Next message | time to the first word of a short message in a long conversation |
| After idle unload | time to the first word after the engine was stopped for being idle |
| Memory | engine memory with a full 16k conversation |

**Method.** One warm-up run, not counted; then at least three runs, reporting the median and the
range. Alternate before and after rather than running all of one first, so the computer's
temperature does not decide the result. Name the engine build, the model file, the machine and the
date. `tools/bench/engine_bench.py` covers reading and writing speed.

## 5. Checklist for pull requests

Copy into the pull request and answer each line with yes, no or not affected.

```markdown
Local inference and chat (docs/local-inference-and-chat.md)
- [ ] The start of the prompt stays the same between messages (R1). Per-question content is in the user message; nothing in the system message changes by itself.
- [ ] No sliding window: old messages leave only through a summary (R1, R2).
- [ ] Every new request to the local model that is not the person's answer goes through giving_way and keeps nothing when stopped (R3).
- [ ] Work for the question before its answer runs inside generations.first() or after _begin (R3).
- [ ] No model is loaded only for background work; no background work goes to a cloud or company model (R4).
- [ ] New prompt text is counted and reserved; inputs and outputs are capped (R5, R6).
- [ ] New or changed prompts tested on Light and Standard, in two languages, three runs each, every run usable (R7).
- [ ] Engine flags: unchanged, or changed within IPC-31 with measurements on the CPU and Vulkan builds (R8).
- [ ] Measurements in the description where R5, R6 or R8 apply (section 4).
```

Open problems in this area (the engine losing the conversation when it is unloaded, the build's
age, the MoE expert cache on Vulkan, summary quality, one slot and future features) are in
[gap-log.md](gap-log.md). Discuss a change there before building it.
