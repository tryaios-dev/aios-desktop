# ADR 0021 — Files in a conversation: two stores and the wall between them

**Status:** proposed · **Date:** 2026-12-15

Changed by [ADR 0023](0023-documents-to-linked-models.md): with D1, files can go to a linked model,
masked and after Allow once.

**Context.** Until now a file could be used in a conversation only after it had been added to
My secure knowledge. The spec "Files in a conversation v1.0" (F1–F14, R1–R14, B1–B14, C1–C20,
T1–T18) lets a person add a file straight into a conversation with the + button, a drop or a
paste, ask about it, and decide whether it is also kept in the library. Documents from My secure
knowledge never leave this computer. A file added to a conversation that runs on a linked model
needs a rule of its own (decision D1). The spec asks for this ADR before the build. It names it
ADR 0020, but that number is already taken by network security v2, so this is 0021.

**Decision.**
- **Two stores.** The files of a conversation live in their own table, `chat_files` (migration
  0031), with the conversation. They are never rows of `knowledge_docs`. `message_files` records
  the files each question was asked with and what the answer was given from each ("Read in full",
  "pages 7, 8 and 12 of 42"). A removed file leaves its name there, without its id (C19).
- **The wall is in the code, not in a mark on a row.** `apps/attachments` and `apps/chat/files.py`
  never read `knowledge_docs` (a test reads their source to check this). `_knowledge_note` still
  returns nothing unless the model is local. If the library and the files shared a store, the rule
  that documents never leave would depend on a flag on each row. Kept apart, the code that sends a
  file never opens the library (R4).
- **Only the text is kept.** The backend reads the file where it is, with the library's own reader
  (`aios_backend/library/reader.py`, moved there from `apps/knowledge` so that both apps can use
  it, R13). Only the text it read is kept, in the encrypted database (R8). The file is never
  copied. Its path is kept only for Also keep in My secure knowledge, and only Electron main reads
  it (B3, B13).
- **The window passes no path.** The picker runs in Electron main. For a drop or a paste the
  preload works out each File's path with `webUtils`. The window only hands over File objects, so
  it cannot name a path of its own (B3, T3). An item with no file on disk behind it is refused with
  its reason (C4).
- **One reader, the same kinds.** The reader now also reads code, data and config files, tsv and
  notebooks. It refuses key and password files by their name, files that are not text, and Office
  files that would unpack to more than 500 MB. The library reads and refuses the same kinds
  (section 03, R6, R14).
- **Local only until D1 is approved.** (Changed by ADR 0023.) On any model other than the AI on this computer, nothing of
  a file is sent. The line under the answer says so ("Not sent: files are used with the AI on this
  computer only") and offers Answer on this computer (C9). Allow once with files, masking of file
  text, Review and the cost count (F12, F13, R5, B11, T8–T10, T16) are built once D1 is approved;
  that work is planned separately. D2 (Restricted projects) follows from this: today files stay on
  this computer there too.
- **Answers keep their origin.** An answer the local AI wrote from files is marked
  (`knowledge.from_files`). Like an answer from documents, it stays behind when the conversation
  moves to another model, unless the person adds it (R11, T18).
- **Activity without content.** `file_added`, `file_used` and `file_removed` carry ids, kinds and
  counts, never a name or any text (R12, T14).

**Consequences.** A conversation's files are gone with the conversation (cascade) and its text is
gone with the file (R9). The library is untouched unless the person ticks Also keep in My secure
knowledge, which calls the library's own add into Added one by one (F10, B13). Sending file text
to a linked model later means passing the file note through the masking that already covers the
rest of the request.
