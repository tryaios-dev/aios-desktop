# ADR 0023 — Documents to linked AI models: two stores, one door

**Status:** proposed · **Date:** 2026-12-21

**Context.** Until now no text of My secure knowledge, and no text of a file added to a
conversation, reached a linked AI model. The spec "Document masking v1.0" (F1–F14, R1–R18,
B1–B21, C1–C23, T1–T22) lets the person allow it, by collection and by question, with private
details hidden. "Security levels v1.0" came in after it and left this door shut until now. It rests on two decisions that need approval: D1 (documents may leave, by
collection) and D2 (nothing from a Sensitive project leaves; its class is still stored as `restricted`). This ADR changes ADR 0021, which
kept both kinds of text on this computer until D1.

**Decision.**
- **The security level is the switch.** The spec's own switch on a collection (F1, F2, R2) is not
  built: two settings for one question could disagree. RESTRICTED and GENERAL RELEASE let documents
  go to linked models, and the other levels never do. New collections are SECRET, so nothing leaves
  until the person lowers one, and that window says what is sent. The organisation can shut the
  door for everyone (`linked_documents`): those two levels can then not be chosen.
- **A document's own level is never erased by its collection.** This departs from R13 of Security
  levels, where a collection that reached a document's level took it over: raising a collection and
  lowering it again then released a SECRET document. The own level now stays, also while it is
  redundant, and so does the level a saved result gets from its sources. Only the person removes
  one, document by document; the window that changes a collection lists them and keeps them all by
  default. Own levels erased before this change cannot be brought back.
- **What was sent may have to stay later.** Before each request to a linked model AIOS checks
  again: an answer from a document stays once a source is raised above RESTRICTED or the project is
  made Sensitive, and so does a summary made from that answer, whoever wrote it. Each summary keeps
  the ids of the answers it read (`summaries.read_answers`, migration 0036). Removing a raised
  document leaves its answers at the raised level, and raising a document ends its release.
  What a model already received cannot be recalled.
- **GENERAL RELEASE sends names of people, companies and places as written** (Security levels R8).
  Every other private detail is hidden, and so is a name the same request hides elsewhere.
- **Two stores, one door.** `chat_files` and `knowledge_docs` stay apart. `library/door.py` is the
  only code that hands text of either to a request for a linked model. It checks the gates each
  time: the document's level lets it go and the organisation did not shut the door, the project is not
  Sensitive, the document is not held back, and its private details were found by the detector in
  use. The refusals of the local path (`_knowledge_note`, `documents.plan`) stay as they were: on
  a linked model they give nothing.
- **The door is in `library/`, not in `apps/knowledge` as the spec says.** Chat calls it, and apps
  never import each other (import-linter). The reader moved there for the same reason.
- **Private details are found before a question, not during one.** A background check
  (`apps/knowledge/finds.py`) reads each ready document once with the current detector and keeps
  what it found in `knowledge_finds`. A file of a conversation keeps its own (`chat_files.finds`).
  The check gives way to answers, and starts again when the detector changes. While an AI model is
  linked it reads the whole library. Without one it reads only the collections whose level lets
  documents go: the names model takes several hundred MB of memory, which nobody asked for otherwise.
- **Prepared, then sent.** The preview makes the whole request and masks it. It is kept in memory
  once per conversation, and deleted when it is taken, refused or ten minutes old, whichever comes
  first. The send names it (`prepared_id`), makes the request again, with every gate, and compares
  the parts, their labels and the question with what was shown. If one byte differs
  (`prepare_again`) or the ten minutes passed (`prepare_expired`), nothing is sent and the window
  opens again by itself, with the parts picked again and the reason. A web search made for the
  question is kept until the send succeeds, so it is not made or paid for twice. Making the request
  again, rather than keeping the text, means a document released or removed in between is noticed.
  The prepared request is also for one model: moved to another, it is refused.
- **A linked model's answer keeps its documents' level.** It goes along with later questions only
  while that level lets it, so raising a collection also holds back what was answered from it. An
  answer AIOS or the local AI wrote on this computer stays here.
- **Every send asks.** Without a `prepared_id` no document text goes, whatever the window sends.
- **One table for the request.** The question, the history, the parts and the web pages are masked
  together (`privacy.mask` with `Part`), so a person has one placeholder everywhere. Web pages get
  the lighter rule: public names stay, what the conversation hides is hidden there too.
- **Results about a hidden detail stay here.** When the words of a search hold a detail the request
  hides, its results show who or what it is, masked or not: the facts give it away, not the
  wording. They do not go to the linked model, and no later search round reads them. The person
  answers on this computer, where the local AI reads them as they are, or always sends the detail
  in this conversation (`held` in the search response, `search_names_hidden`). This goes beyond
  R16 and T19 of the spec.
- **A last check.** The masked request is searched for every hidden value, ignoring case, spaces,
  line breaks and joining marks. What it finds is hidden and counted in the log
  (`masking_repaired`). If a value cannot be hidden, nothing is sent.
- **What the model gets is plain.** "Document 1, page 4" or "File 1": no file name, no notes the
  local AI wrote, at most 8,000 tokens of library text and 50,000 of files. A number stands for one
  document or file in the whole conversation, also after it is removed. The passage marks of an
  earlier answer ([1]) are left out when it is sent again: they are other passages by then.
- **The library itself is answered here.** A list, a count or a summary of the library needs file
  names and the local AI's notes, which never leave (R6). In a conversation with a linked model
  AIOS writes that answer by code, on this computer, and the conversation stays on its model (F8).
  Nothing is sent, so nothing is asked, and evidence says "local". Later questions tell the linked
  model only that AIOS answered here.
  This is only for questions about the person's own documents: "how many files does Linux open?"
  goes to the model as before. The summary of one document is a question about what it says, so
  parts spread over it are sent, after Allow once, as for a chosen file.
- **The record holds no real value.** `masking_parts` keeps each part as it was sent, with
  placeholders. It belongs to the message and to the document or file, so removing either removes
  the text in the same step (R15).

**Where this differs from the spec, on purpose.**
- B1: the door is in `library/`, not `apps/knowledge`, because apps never import each other.
- B3, B19, B20: private details are found by the background check, not as each document or file
  is read, and only once a model is linked or the collection's level lets documents go: the names model takes
  several hundred MB.
- B11: the last check does not look for a value in a spelling that is also an ordinary word
  ("rose" for Rose); an initial counts with its dot ("A.Rose").
- B10, B11, C4: a hidden name the person types in lower case or in capitals ("ask rossi", "pay the
  bill") cannot be told from the word: the names model reads names by their capitals. As C4
  says, such a copy goes as written. Allow once lists each one in its sentence, and "Hide this one"
  hides that copy only, in this request and whenever its message goes again (kept with the
  conversation as the copy's id: the word and the 40 characters on each side). This covers a
  one-word name, even one only the names model found (B10), and the surname of a hidden name. It
  covers typed text only: a document or a web page is not the person's typing. A word in the
  common-word list ("may") is never listed, and a name the organisation locks is hidden without a
  question. Voice mode asks nothing, so there the copy goes as written.
- C4: a capitalised surname of a known name is hidden alone too ("Maria Rose grows a rose. Ms
  Rose waters it": both "Rose" are hidden), where C4 leaves May, Rose or Bill alone as written.
  A capital is taken as a name: the text also writing the word in lower case changes nothing, and
  the copy in lower case is the person's to hide (above). Only a surname in the common-word list
  (stop words, "May") is not spread, so "May I ask" stays as written.
- B12: the send builds the request again and compares it with what was shown, rather than sending
  the kept result: web pages are fetched after Allow once, so part of the request does not exist
  then.
- Files in a conversation C16: on this computer files give way to web results; for a linked model
  the web results give way. They arrive after Allow once, and files picked again for less room
  would no longer be what was shown: the send would be refused, or allowed twice. Web results get
  what is left by the allowed text, the question and the newest messages (up to a quarter of the
  model's room, as when a conversation is summarised). The last pages of each search go first.
- B13: the parts as sent are kept in their own table, `masking_parts`, not in `masking_records`, so
  removing a document or a message removes its parts in the same step (R15).
- F11: Answer on this computer moves the whole conversation here, not one question: the next
  question would otherwise send it to the linked model.
- R16, T19: results of a search for a hidden detail do not go at all (above).

**Accuracy (T1, T3 to T5).** Measured on 18 and 19 December 2026 to choose the names model (D7),
with scripts kept outside this repository, not yet on the whole build. privaite found 138 of 151
names in the labelled set (91%) with no ordinary word hidden, and 88% of 4,695 names in public
Italian and English text (spaCy: 61%). It hid at most 2.0 ordinary words in 1,000 on every kind of
public text. So T4 (90%) is met on the labelled set and just missed on public text, and T5 (fewer
than 3 in 1,000) is met. T3 (98% of emails, phones, accounts, cards, ID numbers and dates of birth)
has not been measured on a set: the tests check examples. T1, this baseline on the build itself,
is still to do.

**What this does not do.** Masking hides what AIOS recognises; the rest of the text is sent, and
the screens say so. A linked model gets no tools, and AIOS opens no address for it. Text that was
sent unhidden can still be put into a link by the model, and goes to that site if the person opens
it; a placeholder inside a link's address is never replaced (R12). A tool that opens addresses for
a linked model would need its own decision, with a fixed list of places it may reach.

**Consequences.**
- Migration 0037: `knowledge_finds`, `masking_parts`, and columns on `knowledge_docs` and
  `chat_files`. Migration 0038: the index each question reads the catalogue and the door from.
- `linked_documents: false` in `operator.json` keeps documents and files here for everyone. So does
  switching prompt masking off: unmasked documents never leave.
- New projects start Sensitive today, so with D2 their documents never leave until the person
  changes the class. The spec leaves the default for a new project open.
