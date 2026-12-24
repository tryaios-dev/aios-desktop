"""What a question asks of the library (whole-library spec v1.0, B6).

Normal chat, or one of four kinds: find or list files, answer from the best passages, summarise
the library, or a question across many files. Fixed patterns first, in English and Italian; no
extra AI request. A question that does not point at documents stays normal chat (B8, T7): the
library is used when the question asks for it or names a file, never because some passage
happens to match.

A short follow-up (fewer than ``FOLLOW_UP_WORDS`` words) after an answer from documents keeps
using them, searched together with the question before it (B7, C10).

Then, with the search model, closeness to example questions (B6, ``by_examples``). The plain
closeness of the pinned model does not tell questions apart (measured on the test library:
normal chat reached 0.85, questions about documents 0.83), so the margin between the closest
kind example and the closest normal chat example decides, and only above ``MARGIN``.
"""

import re
from enum import StrEnum
from typing import Any

FOLLOW_UP_WORDS = 6


class Kind(StrEnum):
    NONE = "none"  # normal chat: no documents
    FIND = "find"  # find or list files (from the catalogue and the search)
    ANSWER = "answer"  # the best passages go to the AI
    SUMMARISE = "summarise"  # the whole library, from ready-made summaries
    ACROSS = "across"  # a quick answer, then an offer to check every matching file


_I = re.IGNORECASE

# Words that name documents, in English and Italian.
_DOC = (
    # A saved result is a document of the library too (v1.1 F21): "according to my saved result".
    r"(?:saved\s+(?:results?|answers?|conversations?)|risultat[oi]\s+salvat[oi]|"
    r"documents?|docs?|files?|pdfs?|reports?|contracts?|agreements?|spreadsheets?|sheets?|"
    r"presentations?|slides?|decks?|notes|minutes|policies|policy|handbooks?|manuals?|invoices?|"
    r"offers?|proposals?|plans?|specs?|specifications?|requirements|records|letters?|emails?|"
    r"library|knowledge|documenti|documento|file|contratti|contratto|verbali|verbale|relazioni|"
    r"relazione|fatture|fattura|offerte|offerta|appunti|note|politica|dokumenten?|dokument|"
    r"dateien|datei|vertrag|vertrags|verträgen?|rechnungen?|protokolle?|berichte?|richtlinie)"
)
_MY = (
    r"(?:my|our|the|these|those|i miei|le mie|i nostri|le nostre|nei miei|nelle mie|dei miei|"
    r"meinen?|unseren?|den|dem|der|die)"
)

_SUMMARISE = re.compile(
    r"\b(?:summar(?:y|ise|ize)|overview|riassunto|riassumi|sintesi|panoramica)\b.*\b"
    r"(?:all|every|whole|entire|tutti|tutte|intera)\b.*\b" + _DOC + r"\b"
    r"|^\s*what(?:'s| is| do i have) in my (?:library|knowledge|documents|files)\s*[?.!]*$"
    r"|\b(?:summar(?:y|ise|ize)|overview|riassunto|sintesi) (?:of )?my (?:library|knowledge|"
    r"documents|files)\s*[?.!]*$",
    _I,
)
_ACROSS = re.compile(
    r"\b(?:across|compare|comparing|confronta|confronto)\b.*\b(?:" + _DOC + r"|meetings?|riunioni)"
    r"|\b(?:all|every|each|outstanding|open|pending|tutti|tutte)\b.*\b(?:mentioned|found|listed|"
    r"in|from|nei|nelle|dai|dalle)\b.*\b" + _MY + r"\s+(?:\w+\s+)?(?:" + _DOC + r"|meetings?|"
    r"riunioni)\b"
    r"|\b(?:key|main|all)\s+(?:decisions?|points|actions?|tasks?|risks?|figures)\b.*\b(?:from|of|"
    r"in)\b.*\b(?:my|our|previous|past|last)\b.*\b(?:meetings?|" + _DOC + r")\b",
    _I,
)
_FIND = re.compile(
    r"^\s*(?:please\s+)?(?:find|list|show(?: me)?|search(?: for)?|locate|get me|where (?:is|are)|"
    r"which " + _DOC + r"|trova|cerca|elenca|mostrami|dov'è|dove sono|quali)\b.*\b" + _DOC + r"\b"
    r"|\b(?:latest|newest|most recent|ultima|ultimo|più recente)(?:\s+\w+){0,4}?\s+" + _DOC + r"\b"
    r"|\b(?:latest|newest|ultima|ultimo)\s+(?:version|versione)\s+(?:of|del|della|dello|dei)\s+"
    + _MY
    + r"\s",
    _I,
)
_ANSWER = re.compile(
    r"\b(?:according to|based on|in|from|per|secondo|nel|nella|nei|nelle|dal|dalla)\s+"
    + _MY
    + r"\s+(?:\w+\s+)?"
    + _DOC
    + r"\b"
    r"|\bwhat (?:does|do|did) (?:the|my|our|this|that) (?:\w+\s+){0,2}"
    + _DOC
    + r"\b(?:\s+\S+){0,4}?\s+(?:say|state|mention|require|tell)\b"
    r"|\b(?:in|from|at|during) (?:the|my|our|last|that) (?:\w+\s+)?(?:meeting|call)\b"
    r"|\b(?:cosa dice|che cosa dice|cosa dicono|cosa prevede|quanti|quante)\b.*\b" + _DOC + r"\b"
    r"|\b(?:cosa dice|che cosa dice|cosa dicono)\b"
    r"|\b(?:was steht|was sagt|laut|wie viele)\b.*\b" + _DOC + r"\b"
    r"|\b(?:was steht|was sagt|laut|wie viele)\b.*\b\w*(?:vertrag|richtlinie|protokoll)\w*\b"
    r"|\b(?:the|this|that|il|lo|la|questo|questa)\s+" + _DOC + r"\s+(?:says?|states?|mentions?)\b",
    _I,
)


# "My documents", "my files", "my knowledge", "my secure knowledge", "use my knowledge": the
# person points at their own library, whatever else they ask.
_FILE = r"(?:pdf|docx?|documents?|files?|attachments?|spreadsheet|sheet|excel|slides?|presentation)"
_MINE = re.compile(
    # "nei miei risultati salvati", "dei miei documenti" (found in the T21 evaluation: only
    # "i miei" and "le mie" were known, not with "in" and "di" joined to them).
    r"\b(?:my|our|i miei|le mie|(?:nei|dei|ai|dai|coi|sui) (?:miei|nostri)|"
    r"(?:nelle|delle|alle|dalle|sulle) (?:mie|nostre)|i nostri|le nostre|meine[nr]?|unsere[nr]?)"
    r"\s+(?:secure\s+)?(?:" + _DOC + r")\b"
    r"|\b(?:secure|use my)\s+knowledge\b"
    # "summarise the pdf", "read this file", "explain the document", "check the attachment"
    r"|\b(?:read|summar(?:y|ise|ize)|explain|describe|review|analy[sz]e|check|open|go through|"
    r"look at|tell me about)\s+(?:of\s+|about\s+)?(?:the|this|that|these|those|my|our|a)\s+"
    r"(?:\w+\s+)?" + _FILE + r"\b"
    # "what is in the pdf", "what's this document about", "what does the file contain"
    r"|\bwhat(?:'s| is| are| does| do)\s+(?:in\s+)?(?:the|this|that|these)\s+(?:\w+\s+)?"
    + _FILE
    + r"\b"
    r"|\b(?:in|from|inside)\s+(?:the|this|that|these)\s+(?:attached\s+|uploaded\s+)?"
    + _FILE
    + r"\b"
    # Roman Urdu: "mere document parho", "is file mein kya hai", "pdf ka khulasa batao"
    r"|\b(?:mere|meri|meray|mera|hamare|hamari|apne|apni)\s+(?:sare\s+|saray\s+|sab\s+)?"
    r"(?:documents?|docs?|files?|pdfs?|knowledge|library)\b"
    r"|\b(?:is|iss|us|uss|ye|yeh|wo|woh)\s+(?:"
    + _FILE
    + r"|documents?)\s+(?:mein|me|main|ma|ka|ki|ke|ko)\b"
    r"|\b" + _FILE + r"\s+(?:mein|me|main|ma)\s+(?:kya|kia|kiya)\b"
    r"|\b" + _FILE + r"\s+(?:ka|ki|ke)\s+(?:khulasa|summary|khulaasa)\b"
    r"|\b(?:parho|padho|parh\s+kr|parh\s+kar|padh\s+kar)\b",
    _I,
)
# Words that point at the library, as people mistype them ("documeunt", "knnowledge").
_LIBRARY_WORDS = ("document", "documents", "knowledge", "library", "files")


def respelled(question: str) -> str:
    """The question with near misses of the library words spelled right."""
    import difflib

    out = []
    for word in question.split():
        core = word.strip(".,;:!?()\"'").lower()
        if len(core) >= 5 and core not in _LIBRARY_WORDS:
            close = difflib.get_close_matches(core, _LIBRARY_WORDS, n=1, cutoff=0.8)
            if close:
                word = word.lower().replace(core, close[0])
        out.append(word)
    return " ".join(out)


def points_at_library(question: str) -> bool:
    """The question points at the person's own documents ("read my documents")."""
    return bool(_MINE.search(respelled(question)))


# "How many documents do I have?", "what is in my library": what the person has, without "my
# documents". Not "how many documents do I have to bring".
_HAVE = re.compile(
    r"\b(?:(?:i|we)\s+have|(?:do|did)\s+(?:i|we)\s+have|have\s+(?:i|we)\s+got)\b(?!\s+to\b)"
    r"|\b(?:ho|abbiamo)\b|\bhaben?\s+(?:ich|wir)\b"
    r"|\b(?:my|our|the|mia|nostra|meine[rn]?|unsere[rn]?)\s+(?:library|libreria|bibliothek)\b",
    _I,
)


def about_own(question: str) -> bool:
    """The question is about what the person has, not about documents in general."""
    return points_at_library(question) or bool(_HAVE.search(respelled(question)))


# "How many documents are in my secure knowledge?", "kitne documents hain": a count, which code
# answers from the catalogue (R7), never the AI.
_COUNT = re.compile(
    r"\bhow\s+(?:many|much)\s+(?:\w+\s+){0,2}(?:documents?|docs?|files?|pdfs?)\b"
    r"|\b(?:number|count)\s+of\s+(?:\w+\s+){0,2}(?:documents?|docs?|files?)\b"
    r"|\b(?:kitne|kitni|kitna|kitney)\s+(?:\w+\s+){0,2}(?:documents?|docs?|files?|pdfs?)\b"
    r"|\b(?:documents?|docs?|files?|pdfs?)\s+(?:\w+\s+){0,3}(?:kitne|kitni|kitna|kitney)\b"
    r"|\bquant[ie]\s+(?:documenti|documents?|files?)\b"
    r"|\bwie\s+viele\s+(?:dokumente|dateien|documents?|files?)\b",
    _I,
)


# "Do you have access to my documents?", "can you read my files?", "kya tum mere documents
# parh sakte ho": a question about AIOS itself, which code answers from the catalogue.
_ACCESS = re.compile(
    # "read" asks to read them (a summary), not whether AIOS can: not here.
    r"\b(?:do|did|can|could|are|have)\s+you\s+(?:\w+\s+){0,3}(?:access|see|reach)\b"
    r"(?:\s+\w+){0,4}\s+(?:documents?|docs?|files?|knowledge|library)\b"
    r"|\b(?:have|got|has)\s+(?:\w+\s+){0,3}(?:documents?|docs?|files?|knowledge|library)\s+access\b"
    r"|\baccess\s+(?:to\s+)?(?:\w+\s+){0,2}(?:documents?|docs?|files?|knowledge|library)\b"
    r"|\b(?:parh|padh|dekh)\s+(?:sakte|sakta|sakti)\b",
    _I,
)


def asks_access(question: str) -> bool:
    """The question asks whether AIOS can use the person's documents."""
    return bool(_ACCESS.search(respelled(question)))


def asks_count(question: str) -> bool:
    """The question asks how many documents there are."""
    return bool(_COUNT.search(respelled(question)))


def classify(question: str, names_a_file: bool = False) -> Kind:
    """The kind of question. ``names_a_file``: the question names a document in the library
    (``search.named``), which on its own points at documents."""
    q = respelled(" ".join(question.split()))
    if not q:
        return Kind.NONE
    if asks_count(q) or _SUMMARISE.search(q):
        return Kind.SUMMARISE
    if _ACROSS.search(q):
        return Kind.ACROSS
    if _FIND.search(q):
        return Kind.FIND
    if _ANSWER.search(q) or _MINE.search(q) or names_a_file:
        return Kind.ANSWER
    return Kind.NONE


def is_follow_up(question: str) -> bool:
    """A short question that carries on from the one before it (B7)."""
    return 0 < len(question.split()) < FOLLOW_UP_WORDS


# ---------------------------------------------------------------- closeness to examples (B6)
# Example questions of each kind, and of normal chat, in English, Italian and German. A question
# the patterns leave as normal chat takes a kind only when it is clearly closer to that kind's
# examples than to any normal chat example (by ``MARGIN``, measured on the test library).
EXAMPLES: dict[Kind, tuple[str, ...]] = {
    Kind.FIND: (
        "Find the latest version of the report",
        "Which of my files mention this supplier?",
        "Show me every document about the budget",
        "Trova il contratto con il fornitore",
        "Finde den Vertrag mit dem Lieferanten",
    ),
    Kind.ANSWER: (
        "What does the contract say about penalties?",
        "According to my documents, when is the deadline?",
        "What was decided in the last meeting?",
        "Cosa dice il contratto sul pagamento?",
        "Was steht im Vertrag zur Zahlung?",
        # Everyday questions about the person's own organisation, as people ask them without
        # naming a document (found in QA: each of these stayed normal chat).
        "How many days of holiday do our employees get?",
        "When does the warranty of our laptops end?",
        "What is the budget for our firewall replacement?",
        "How long do we keep our backups?",
        "What is our hotel limit per night on business trips?",
        "Which supplier delivers to our warehouse on Tuesdays?",
        "Quanti giorni di ferie hanno i nostri dipendenti?",
        "Wie viele Urlaubstage haben unsere Mitarbeiter?",
    ),
    Kind.SUMMARISE: (
        "Summarise all my documents",
        "What is in my library?",
        "Riassumi tutti i miei documenti",
    ),
    Kind.ACROSS: (
        "List all the open tasks in my files",
        "Compare the prices across my documents",
        "Elenca tutte le attività aperte nei miei file",
    ),
}
CHAT_EXAMPLES: tuple[str, ...] = (
    "Write a short poem about the sea",
    "What is the capital of Italy?",
    "Explain how photosynthesis works",
    "Translate this sentence to German",
    "Give me a recipe for dinner",
    "How do I fix an error in my Python code?",
    "Tell me a joke",
    "Draft an email to thank a colleague",
    "What is a notice period in general?",
    "How do I write a good meeting agenda?",
    "Scrivi una poesia sull'estate",
    "Erkläre mir, wie ein Motor funktioniert",
    # General questions that sound like the everyday ones above, so those win only when they
    # are about the person's own organisation.
    "How many days are there in a leap year?",
    "What does a laptop warranty usually cover?",
    "How do I plan a budget for a family holiday?",
    "What is a good way to back up my phone?",
    "How much does a hotel in Rome usually cost?",
    "What is the best time to visit Japan?",
    "Who wrote Romeo and Juliet?",
    "Quanti giorni ha un anno bisestile?",
    "Wie viele Tage hat ein Schaltjahr?",
)
MARGIN = 0.10  # measured: normal chat reached +0.087, "Which tasks are still open?" +0.145

_example_cache: dict[str, tuple[list[Kind], Any, Any]] = {}


def by_examples(embedder: Any, question: str) -> Kind:
    """The kind of question by closeness to the example questions (B6), with the search model;
    normal chat unless a kind's examples are closer than any chat example by ``MARGIN``."""
    import numpy as np

    name = str(getattr(embedder, "name", ""))
    if name not in _example_cache:
        kinds = [k for k, qs in EXAMPLES.items() for _ in qs]
        texts = [q for qs in EXAMPLES.values() for q in qs]
        _example_cache[name] = (kinds, embedder.embed(texts), embedder.embed(list(CHAT_EXAMPLES)))
    kinds, docs, chat = _example_cache[name]
    q = embedder.embed([question])[0]
    doc_scores = np.asarray(docs) @ q
    best = int(doc_scores.argmax())
    if float(doc_scores[best]) - float((np.asarray(chat) @ q).max()) >= MARGIN:
        return kinds[best]
    return Kind.NONE
