# ADR 0023 — Documents to linked AI models: two stores, one door

**Status:** proposed · **Date:** 2026-12-21

**Context.** Until now no text of My secure knowledge, and no text of a file added to a
conversation, reached a linked AI model. The spec "Document masking v1.0" (F1–F14, R1–R18,
B1–B21, C1–C23, T1–T22) lets the person allow it, by collection and by question, with private
details hidden. It rests on two decisions that need approval: D1 (documents may leave, by
collection) and D2 (nothing from a Restricted project leaves). This ADR changes ADR 0021, which
kept both kinds of text on this computer until D1.

**Decision.**
- **Two stores, one door.** `chat_files` and `knowledge_docs` stay apart. `library/door.py` is the
  only code that hands text of either to a request for a linked model. It checks the gates each
  time: the collection is switched on and not locked by the organisation, the project is not
  Restricted, the document is not held back, and its private details were found by the detector in
  use. The refusals of the local path (`_knowledge_note`, `documents.plan`) stay as they were: on
  a linked model they give nothing.
- **The door is in `library/`, not in `apps/knowledge` as the spec says.** Chat calls it, and apps
  never import each other (import-linter). The reader moved there for the same reason.
- **Private details are found before a question, not during one.** A background check
  (`apps/knowledge/finds.py`) reads each ready document once with the current detector and keeps
  what it found in `knowledge_finds`. A file of a conversation keeps its own (`chat_files.finds`).
  The check gives way to answers, and starts again when the detector changes. While an AI model is
  linked it reads the whole library. Without one it reads only the collections the person switched
  on: the names model takes several hundred MB of memory, which nobody asked for otherwise.
- **Prepared, then sent.** The preview makes the whole request and masks it. It is kept in memory
  once per conversation, and deleted when it is taken, refused or ten minutes old, whichever comes
  first. The send names it (`prepared_id`), makes the request again, with every gate, and compares
  the parts, their labels and the question with what was shown. If one byte differs
  (`prepare_again`) or the ten minutes passed (`prepare_expired`), nothing is sent and the window
  opens again by itself, with the parts picked again and the reason. A web search made for the
  question is kept until the send succeeds, so it is not made or paid for twice. Making the request
  again, rather than keeping the text, means a document released or removed in between is noticed.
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
  is read, and only once a model is linked or the collection is switched on: the names model takes
  several hundred MB.
- B11: the last check does not look for a value in a spelling that is also an ordinary word
  ("rose" for Rose); an initial counts with its dot ("A.Rose").
- B10, B11, C4: a hidden name the person types in lower case or in capitals ("ask rossi", "pay the
  bill") cannot be told from the word: the names model reads names by their capitals. As C4
  says, such a copy goes as written. Allow once lists each one in its sentence, and "Hide this one"
  hides that copy only, in this request and whenever its message goes again (kept with the
  conversation as the copy's id: the word and the 40 characters on each side). This covers a
  one-word name, even one only the names model found (B10), and the surname of a hidden name
  that linking leaves out because the text writes it in lower case. It covers typed text only: a
  document or a web page is not the person's typing. A word in the common-word list ("may") is
  never listed, and a name the organisation locks is hidden without a question. Voice mode asks
  nothing, so there the copy goes as written.
- B12: the send builds the request again and compares it with what was shown, rather than sending
  the kept result: web pages are fetched after Allow once, so part of the request does not exist
  then.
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
- Migration 0035: `knowledge_finds`, `masking_parts`, and columns on `knowledge_docs`,
  `knowledge_scopes` and `chat_files`.
- `linked_documents: false` in `operator.json` keeps documents and files here for everyone. So does
  switching prompt masking off: unmasked documents never leave.
- New projects start Restricted today, so with D2 their documents never leave until the person
  changes the class. The spec leaves the default for a new project open.
