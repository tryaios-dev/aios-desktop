# ADR 0019 — Web search with the person's own key

**Status:** proposed · **Date:** 2026-12-09

**Context.** In testing, everyday questions (restaurants, opening hours, dates) were refused or
answered from memory, sometimes wrongly. The designs "AIOS Web Search" (requirements F1–F10,
R1–R10, B1–B8, tests T1–T10) add one web search for every AI model: the person links their own
Staan or Brave Search key, switches on Search the web in a conversation and checks the exact words
before every search. AIOS runs no search server and holds no search key of its own (R10). This is
option A; T10 tests the AIOS search server of option B and does not apply.

**Decision.**
- **A search service is linked like a model.** Staan and Brave Search are rows on Add resources
  to my AI (`linked_resources`, kind `search`). The key is read from the clipboard by Electron
  main, checked, kept only in the OS key store and the clipboard cleared (invariant 3). One service
  at a time: linking the second unlinks the first once the new key is checked. Neither service
  documents a check that spends nothing, so the check is one search for one result, counted in the
  month's usage. Each row keeps its search language (Staan's `market`, Brave's `search_lang`).
- **The limit is money at list price, free part included.** Staan in euros (2 credits, €0.004, a
  search with page text; €4 free a month), Brave in dollars ($0.005 a search; $5 free). The choices
  start at the free part, so the first costs nothing; there is no "No limit", because Staan has no
  cap of its own. AIOS counts each search in `web_searches` and checks before a round is sent: a
  round that would pass the limit sends nothing (R7, T7).
- **One door per service.** `aios_backend/websearch` calls `api.staan.ai` or
  `api.search.brave.com` through the network door, allowing only that host on every hop; the
  allowlist gains two rows of a new kind, `search`, open only while the service is linked and
  "Allow web search" is on in Settings (R1, R4, B6). Results come back with the passages that fit;
  AIOS opens none of the pages (R4).
- **Rounds the window drives, not a paused request.** `POST .../search/suggest` asks the
  conversation's own model, in a plain side request of at most 20 seconds, for up to three
  searches in the search language; nothing usable gives the first 300 characters of the message
  as typed (F3, B2). The window
  shows the words in a card in the conversation; `POST .../search/run` sends exactly the words the
  person checked, each search on its own with a 10 second limit (R2, R3, T3). The model may ask for
  more after reading what was found; it ends when the model has enough, on Answer now, at the limit
  or when its room is full (F5, R6). The round's pages are kept in memory, per conversation, until
  the answer is sent or 30 minutes pass.
- **Results go in front of the question, for every model.** Like documents, as plain text marked as
  untrusted, never to be followed (R5, T9): about 2,000 tokens a round and 6,000 in all for the
  local model, about 8,000 a round for others, cut to half the model's room. With a linked model,
  Allow once is asked once for the question and covers the word suggestions and the results; the
  side request is masked like any send, and so are the results (B7).
- **Words taken from the conversation are marked, for every model.** A suggested search holding an
  email, number, name or other private detail (the masking finders) that is also in the question,
  an earlier message or a chosen document is shown marked, as is one holding a detail hidden from a
  linked model, so a hostile page cannot get the AI to search for private text unnoticed (flows
  decision 4). Places and company names are not marked: "restaurants in Bucharest" and
  "Microsoft annual report 2025" are ordinary searches, and a warning on them would be ignored.
- **No AIOS search with Perplexity.** Perplexity searches the web itself, so in its conversations
  the switch cannot be turned on, `suggest` and `run` are refused (`searches_the_web_itself`) and
  the model gets no "search is off" note (flows decision 6). Nobody searches, or pays, twice.
- **Kept with the answer, recorded without content.** The words sent and the title and address of
  each page the AI was given stay with the answer in chats.db (encrypted) and are shown under it
  (F7, B8). The page text is never written to disk: Brave's terms allow only temporary storage, so
  it is kept in memory for the last 50 answers, until the app closes or a day passes. Each search is one `web_search` evidence event (service, status, number of results),
  never the words (R8); asking the model for words is an `inference_completed` with `purpose`
  `search_words`.
- **Search off says so.** With Search the web off (every new conversation, F1), the model is told
  it cannot look things up and to say so in one line, pointing to the switch (F9).

**Consequences.**
- A question with search on can need several model calls before the answer; the local model's
  budget is small on purpose (the 8 GB test laptop reads a long prompt slowly).
- Ask again reads the same pages without searching again while their text is in memory. After
  that, with Search the web on, the window searches again for the question (checked as usual) and
  the new answer reads and keeps the new pages; with it off, the answer is written without pages
  and is no longer marked. The earlier searches still count in the month.
- What Staan replies to a wrong key or an empty balance is not documented: any 401 or 403 is a
  refused key, any other refusal "did not run the search". The trial (delivery step 1) reads the
  real replies, and the wording is changed then if needed.
- The browser preview cannot link a search service, so its switch says to link one first.

**Where.** `services/backend/aios_backend/websearch/`, `apps/chat/searching.py` and the search part
of `apps/chat/service.py`, `apps/resources`, migration 0024; `apps/ui/src/lib/webSearch.ts`,
`features/chat/search/`, `features/resources/SearchLinkDialog.tsx`,
`features/setup/steps/SearchStep.tsx`; `contracts/network-allowlist/v1/allowlist.json`,
`contracts/evidence-wire-format/v1/spec.md`.
