"""Placeholders in, real values back (prompt masking, spec sections 4 and 7).

``mask`` replaces private details in every message of one request with numbered placeholders
([EMAIL_1], [EMAIL_2], ...): the same value gets the same placeholder in every message, and every
copy of a value found once is hidden too. A conversation keeps its table (``table``: placeholder ->
value, stored encrypted with it by chat), so a name keeps its placeholder from one message to the
next and what Review shows is what is sent. The table is never logged or sent anywhere. Values the
person chose to send (``Policy.send``) go as they are. ``restore`` and ``stream`` put the values
back in the answer.

A message can be made of ``Part``s, each with its own rule: typed text, a page of a document,
a web page (Document masking specs B7). Before the request is returned it is searched once more
for every value it hides, however it is spaced, cased or joined (B11): a copy that was missed is
hidden, and if one is still there after that nothing is sent (``Leak``). A copy of a hidden name
the person typed in lower case ("ask rossi") goes as written, unless they chose to hide that copy
(``Unsure``).
"""

import hashlib
import html
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import pairwise

import aios_backend.privacy.rules as rules_module
from aios_backend.privacy import names
from aios_backend.privacy.detect import (
    CATEGORIES,
    ENTITY_CATEGORIES,
    MODEL_CATEGORIES,
    Span,
    find,
    generalised_age,
)
from aios_backend.privacy.entities import not_names
from aios_backend.privacy.rules import Policy, switched_off

INSTRUCTION = (
    "The text contains placeholders in square brackets, such as [PERSON_1]. "
    "Keep every placeholder exactly as written. Do not guess the real values."
)

_NAMES = "|".join(CATEGORIES)
# A placeholder as a model may write it back: with or without brackets, in any case.
_PLACEHOLDER = re.compile(rf"\[?\b({_NAMES})_(\d+)\b\]?", re.IGNORECASE)
# What ends a web address in an answer: only these (a no-break space does not).
_BREAK = re.compile(r"[ \t\r\n]")
_ESCAPE = re.compile(r"\\(.)")
# The longest a placeholder can be, with its brackets ([DATE_OF_BIRTH_123] and some room).
HOLD = 30
# Where letter case makes another value: two such values never share a placeholder.
CASED = frozenset({"PASSWORD", "SECRET", "URL"})
# The same number, however it is spaced: IT60 X054 2811 and IT60X0542811.
NUMBERS = frozenset({"IBAN", "BANK_ACCOUNT", "CARD", "PHONE", "ID_NUMBER"})
_MARKS = re.compile(r"[\W_]+")
_LETTERS = re.compile(r"[^\W_]+")
# The last check looks for values of at least this many letters and digits: a shorter one across
# spaces and marks is too often something else ("4711" in "47.11").
LEAK_CHARS = 5
# What may stand between the letters of a value written another way: spaces, line breaks and
# joining marks. Not the end of a sentence ("Ask Sara. Bianchi is a colour").
_JOIN = re.compile(r"(?!.*\.\s)[\s\-_./'’·\u00ad\u200b]{1,8}", re.S)
# After an initial its dot comes first, and ends no sentence ("A.\nRose").
_AFTER_INITIAL = re.compile(r"\.[\s\-_./'’·\u00ad\u200b]{0,7}")


class Leak(RuntimeError):
    """A value that should be hidden is still in the request. Never says which."""


@dataclass(frozen=True)
class Part:
    """A piece of a message with its own rule. ``light``: a public web page, not searched for
    names (R16). ``finds``: a document's private details, found when it was checked, as (start,
    end, kind); None: the piece is searched like typed text."""

    text: str
    light: bool = False
    finds: tuple[tuple[int, int, str], ...] | None = None


@dataclass(frozen=True)
class MaskedPart:
    """A part as it is sent, with what was found in it (positions in the part as written)."""

    part: Part
    message: int
    text: str
    found: "list[Found]"
    unsure: "list[Unsure]" = field(default_factory=list)


@dataclass(frozen=True)
class Unsure:
    """A copy of a hidden name typed without its capital ("ask rossi", "pay the bill"). The names
    model reads names by their capitals, so only the person can tell it from a word. Most are the
    word (C4): it goes as written, unless they chose to hide this copy (``Policy.hide_here``)."""

    id: str  # ``occurrence``: the same for the same words around it, in later requests too
    start: int  # in its part
    end: int
    value: str  # as written
    name: str  # the hidden name it may be
    key: str | None  # its placeholder when the person hid it; None: sent as written
    before: str
    after: str


# Characters of context on each side of an ``Unsure`` copy: what the window shows, and what tells
# copies apart.
AROUND = 40


def _around(text: str, start: int, end: int) -> tuple[str, str]:
    return text[max(0, start - AROUND) : start], text[end : end + AROUND]


def occurrence(text: str, start: int, end: int) -> str:
    """Which copy it is: the word with the words around it, so the person's choice holds for this
    copy alone, and again when its message goes with the next question."""
    return hashlib.sha256(
        "\0".join((text[start:end], *_around(text, start, end))).encode()
    ).hexdigest()[:32]


def _in_address(before: str) -> bool:
    """True when text after ``before`` belongs to a web address: a value put back there would go
    to that site with one click (R12). The address is read as the window reads it, so one written
    with entities or backslashes counts, and one in angle brackets goes on after a space."""
    line = before[max(before.rfind("\n"), before.rfind("\r")) + 1 :]
    parts = [_BREAK.split(line)[-1]]
    plain = _ESCAPE.sub("  ", line)  # the same length, without what a backslash escapes
    if (opened := plain.rfind("<")) > plain.rfind(">"):
        parts.append(line[opened:])
    return any(
        mark in _ESCAPE.sub(r"\1", html.unescape(part)).casefold()
        for part in parts
        for mark in ("http://", "https://", "www.")
    )


@dataclass(frozen=True)
class Found:
    """One private detail found in one message: where, what kind, and what happens to it."""

    message: int  # index in the request's messages
    start: int  # in its part; a message is one part unless ``mask`` was given ``parts``
    end: int
    category: str
    value: str
    key: str | None  # "PERSON_1" when hidden; None when sent as it is or an age (generalised)
    action: str  # "hidden" | "sent" | "age"


@dataclass
class Masked:
    """One request's masked messages and the table to restore the answer with."""

    messages: list[dict[str, str]]
    table: dict[str, str] = field(default_factory=dict)  # "EMAIL_1" -> value
    counts: Counter[str] = field(default_factory=Counter)  # per category, never values
    sent: Counter[str] = field(default_factory=Counter)  # sent as they are, per category
    found: list[Found] = field(default_factory=list)
    new: dict[str, str] = field(default_factory=dict)  # placeholders first given in this request
    parts: list[MaskedPart] = field(default_factory=list)  # in order, over all messages
    repaired: int = 0  # copies only the last check found

    def restore(self, text: str, before: str = "") -> str:
        """Placeholders this request made become their values again; any other placeholder-like
        text (unknown, or typed by the person) is left exactly as written, and so is one inside a
        web address (R12). ``before``: what the model wrote earlier on the same line."""
        if not self.table:
            return text

        def put_back(m: re.Match[str]) -> str:
            value = self.table.get(f"{m.group(1).upper()}_{m.group(2)}")
            if value is None or _in_address(before + text[: m.start()]):
                return m.group(0)
            return value

        return _PLACEHOLDER.sub(put_back, text)

    def stream(self) -> "Restorer":
        return Restorer(self)


class Restorer:
    """Restores an answer that arrives in chunks: a placeholder can be split across them
    ("[EMA" + "IL_1]"), so text that may still become one is held back, at most ``HOLD``
    characters, until it is complete or clearly is not."""

    _OPEN = re.compile(rf"\[[^\]\s]{{0,{HOLD}}}$")
    _WORD = re.compile(rf"[A-Za-z0-9_]{{1,{HOLD}}}$")

    def __init__(self, masked: Masked) -> None:
        self._masked = masked
        self._held = ""
        self._line = ""  # the line so far, as the model wrote it

    def _maybe_placeholder(self, word: str) -> bool:
        upper = word.upper()
        for name in CATEGORIES:
            prefix = f"{name}_"
            if prefix.startswith(upper) or (
                upper.startswith(prefix) and upper[len(prefix) :].isdigit()
            ):
                return True
        return False

    def feed(self, chunk: str) -> str:
        text = self._held + chunk
        cut = len(text)
        if self._masked.table:
            if (m := self._OPEN.search(text)) is not None:
                cut = m.start()
            elif (m := self._WORD.search(text)) is not None and self._maybe_placeholder(m.group()):
                cut = m.start()
        self._held = text[cut:]
        return self._put_back(text[:cut])

    def flush(self) -> str:
        text, self._held = self._held, ""
        return self._put_back(text)

    def _put_back(self, text: str) -> str:
        out = self._masked.restore(text, self._line)
        self._line = (self._line + text).rpartition("\n")[2]
        return out


def _taken(texts: list[str]) -> dict[str, set[int]]:
    """Placeholder numbers already present in the person's own text, so ours never collide."""
    used: dict[str, set[int]] = {}
    for text in texts:
        for m in _PLACEHOLDER.finditer(text):
            used.setdefault(m.group(1).upper(), set()).add(int(m.group(2)))
    return used


def _category_of(key: str) -> str:
    return key.rsplit("_", 1)[0]


def _letters(text: str) -> tuple[str, list[int]]:
    """The letters and digits of a text in lower case, and where each stands."""
    out: list[str] = []
    at: list[int] = []
    for m in _LETTERS.finditer(text):
        word, low = m.group(), m.group().lower()
        out.append(low if len(low) == len(word) else word)
        at.extend(range(m.start(), m.end()))
    return "".join(out), at


def _plain_values(values: dict[str, str]) -> dict[str, tuple[str, str]]:
    """The values the last check looks for, by their letters and digits: (value, category)."""
    out: dict[str, tuple[str, str]] = {}
    for value, category in values.items():
        plain, _ = _letters(value)
        if len(plain) >= LEAK_CHARS:
            out.setdefault(plain, (value, category))
    return out


def _initials(value: str) -> set[int]:
    """Where the single letters of a name stand among its letters: {0} for "A. Rose"."""
    out: set[int] = set()
    at = 0
    for word in _LETTERS.findall(value):
        if len(word) == 1:
            out.add(at)
        at += len(word)
    return out


def _written_otherwise(
    text: str, values: dict[str, tuple[str, str]]
) -> list[tuple[int, int, str, str]]:
    """Every place a value stands in the text, ignoring capitals, spaces, line breaks and joining
    marks: (start, end, value, category). An initial counts only with a dot after it: "A.Rose" is
    that name, "a rose" is not."""
    plain, at = _letters(text)
    hits: list[tuple[int, int, str, str]] = []
    for wanted, (value, category) in values.items():
        i = plain.find(wanted)
        if i < 0:
            continue
        number = len(wanted) >= 8 and any(c.isdigit() for c in wanted)
        one_word = category in ENTITY_CATEGORIES and len(value.split()) == 1
        initials = _initials(value) if category in ENTITY_CATEGORIES else set()
        while i >= 0:
            stand = at[i : i + len(wanted)]
            start, end = stand[0], stand[-1] + 1
            i = plain.find(wanted, i + 1)
            if not number and (text[start - 1 : start].isalnum() or text[end : end + 1].isalnum()):
                continue  # inside another word
            if any(text[stand[n] + 1 : stand[n] + 2] != "." for n in initials):
                continue  # "a rose"
            gaps = {(n, text[a + 1 : b]) for n, (a, b) in enumerate(pairwise(stand)) if b > a + 1}
            if one_word and not gaps:
                continue  # a name that is also a word: the finder decided by its capitals
            if all(
                gap in value or (_AFTER_INITIAL if n in initials else _JOIN).fullmatch(gap)
                for n, gap in gaps
            ):
                hits.append((start, end, value, category))
    return hits


def _inside(start: int, end: int, other: tuple[int, int, str, str]) -> bool:
    return other[0] <= start and end <= other[1] and (start, end) != other[:2]


def _repair(spans: list[Span], hits: list[tuple[int, int, str, str]]) -> list[Span]:
    """The spans with the missed copies added. One that covers part of a copy (the surname of a
    full name written across two lines) gives way to the whole copy."""
    out = list(spans)
    for start, end, _value, category in sorted(hits, key=lambda h: h[0] - h[1]):
        out = [s for s in out if not (start <= s.start and s.end <= end)]
        for s in out:  # what is hidden already stays, the rest of the copy is added
            if s.start < end and s.end > start:
                start, end = (s.end, end) if s.start <= start else (start, s.start)
        if start < end:
            out.append(Span(start, end, category, 0))
    return sorted(out, key=lambda s: s.start)


def _in_request(known: dict[str, str], texts: list[str]) -> dict[str, str]:
    """The details of the documents that can be in this request: a word of theirs is in it, or
    the number is, however it is spaced. A long customer list then costs nothing."""
    if not known:
        return {}
    words = {w for text in texts for w in _MARKS.split(text.casefold()) if w}
    plain = "\0".join(_letters(text)[0] for text in texts)
    return {
        value: category
        for value, category in known.items()
        if any(w in words for w in _MARKS.split(value.casefold()) if len(w) > 2 or w.isdigit())
        or (any(c.isdigit() for c in value) and _letters(value)[0] in plain)
    }


def mask(
    messages: list[dict[str, str]],
    rules: Policy | None = None,
    *,
    instruct: bool = True,
    table: dict[str, str] | None = None,
    first: str | None = None,
    parts: dict[str, list[Part]] | None = None,
    known: dict[str, str] | None = None,
) -> Masked:
    """Mask every message of one request. With nothing to hide, the messages are returned as
    they are and no instruction is added. ``rules``: switched-off categories, the word lists and
    the values to send as they are (default: everything masked). ``instruct``: tell the model to
    keep placeholders (a chat model; a video prompt gets no instruction). ``table``: placeholders
    the conversation already gave (kept). ``first``: the person's new message; its new values are
    numbered first, so Review (which shows that message alone) numbers them as the send does.
    ``parts``: what a message is made of, by its content; parts that do not make up the content
    are ignored, and it is searched as typed text. ``known``: the private details of the
    documents in the request (value -> category), hidden wherever they appear."""
    rules = rules or Policy()
    entities = rules_module.ENTITIES
    if not rules_module.ENABLED:
        # Switched off by the operator (operator.json): passwords, secrets and what the
        # organisation locked are still hidden; names need no entity model then.
        rules, entities = switched_off(rules), None
    contents = [str(m.get("content", "")) for m in messages]
    units: list[tuple[int, Part]] = []
    for index, content in enumerate(contents):
        made = (parts or {}).get(content, [])
        whole = "".join(p.text for p in made) == content
        units += [(index, p) for p in (made if made and whole else [Part(content)])]
    texts = [p.text for _, p in units]
    send = {v.strip().casefold() for v in rules.send if v.strip()}
    stored = {k: v for k, v in (table or {}).items() if _category_of(k) in CATEGORIES}
    # The spelling a placeholder stands for: the first one seen of a value, whatever its case
    # (outside ``CASED``), and for a linked form ("Ms Bianchi") the full name (B9). The answer
    # gets it back.
    spelling: dict[tuple[str, str], str] = {}

    def fold(category: str, value: str) -> tuple[str, str]:
        if category in NUMBERS:
            return category, _MARKS.sub("", value).casefold()
        return category, value if category in CASED else value.strip().casefold()

    def canon(category: str, value: str) -> str:
        return spelling.get(fold(category, value), value)

    def sendable(category: str, value: str) -> bool:
        return not rules.fixed(category, value) and (
            value.strip().casefold() in send or canon(category, value).strip().casefold() in send
        )

    # The entity model reads each text once per request, however often it is searched.
    read: dict[str, list[tuple[int, int, str]]] = {}

    def entities_of(text: str) -> list[tuple[int, int, str]]:
        if text not in read:
            read[text] = list(entities(text)) if entities is not None else []
        return read[text]

    def spans_of(part: Part, known: dict[str, str]) -> list[Span]:
        finder: Callable[[str], list[tuple[int, int, str]]] | None
        finder = entities_of if entities is not None and not part.light else None
        if part.finds is not None:  # read when the document was checked
            finds = [f for f in part.finds if f[2] in MODEL_CATEGORIES]
            finder = lambda _text: finds  # noqa: E731
        return find(
            part.text,
            hide=rules.hide,
            allow=rules.allow,
            off=rules.off,
            entities=finder,
            health=rules.health,
            known=known,
            keep=rules.locked,
            org_hide=rules.org_hide,
            light_off=rules.light_off | (rules_module.LIGHT_RULE_OFF if part.light else set()),
        )

    # What the conversation already hides is found wherever it appears; so is every value found
    # once in this request (a second pass), so no copy of it goes out, and every form of a name
    # (B9). A single word only the entity model found is hidden where it stands (B10).
    seen = {v: _category_of(k) for k, v in stored.items()}
    kept = {v: c for v, c in seen.items() if not sendable(c, v)}
    found = [spans_of(part, kept) for _, part in units]
    for value, category in _in_request(known or {}, texts).items():
        if category in CATEGORIES and (category not in rules.off or rules.fixed(category, value)):
            seen.setdefault(value, category)
    for text, spans in zip(texts, found, strict=True):
        for span in spans:
            if span.category != "AGE":
                seen.setdefault(text[span.start : span.end], span.category)
    # The conversation's own values keep their placeholder (voice R6); a value first found in
    # this request may be a form of a name and get that name's.
    for key, value in stored.items():
        spelling.setdefault(fold(_category_of(key), value), value)
    forms = names.linked(seen, texts, stored.values())
    for form, (name, category) in forms.items():
        spelling.setdefault(fold(category, form), canon(category, name))
    for value, category in seen.items():
        spelling.setdefault(fold(category, value), value)
    more = dict(kept)
    for value, category in (*seen.items(), *((f, c) for f, (_n, c) in forms.items())):
        lone = category in ENTITY_CATEGORIES and len(value.split()) == 1 and value not in forms
        if not lone and not sendable(category, value):
            more.setdefault(value, category)
    if len(more) > len(kept):
        found = [spans_of(part, more) for _, part in units]

    # The last check (B11): copies of a hidden value the finders missed, because of a line break,
    # double spaces or joining marks.
    allowed = {a.strip().casefold() for a in rules.allow}

    def hides(category: str, value: str) -> bool:
        return rules.fixed(category, value) or (
            category not in rules.off and value.strip().casefold() not in allowed
        )

    hidden = {value: category for value, category in more.items() if hides(category, value)}
    checked = _plain_values(hidden)
    repaired = 0
    for i, text in enumerate(texts):
        missed = [
            hit
            for hit in _written_otherwise(text, checked)
            if not any(s.start <= hit[0] and hit[1] <= s.end for s in found[i])
        ]
        if not missed:
            continue
        for start, end, value, category in missed:
            spelling.setdefault(fold(category, text[start:end]), canon(category, value))
        found[i] = _repair(found[i], missed)
        repaired += len({h[:2] for h in missed if not any(_inside(*h[:2], m) for m in missed)})
        for start, end, _value, _category in missed:
            shown = [n for n in range(start, end) if text[n].isalnum()]
            if not all(any(s.start <= n < s.end for s in found[i]) for n in shown):
                raise Leak("a hidden value is still in the request")

    # A hidden name typed otherwise than it is written ("ask rossi"): the last check and B10
    # leave a one-word name to the finders, which read names by their capitals. So is the surname
    # of a hidden name that linking left out because the text writes it in lower case (C4). Such a
    # copy goes as written and is listed, so the person can hide it. Only typed text: a page or a
    # document is prose.
    typed = [i for i, (_, part) in enumerate(units) if not part.light and part.finds is None]
    lower = {  # written in lower case or in capitals: a copy that may be doubtful
        w.casefold() for i in typed for w in _LETTERS.findall(texts[i]) if not w.istitle()
    }
    words: dict[str, tuple[str, str, str]] = {}  # folded -> (as the name writes it, name, kind)
    for value, category in (*hidden.items(), *seen.items()):
        one_word = category in ENTITY_CATEGORIES and len(value.split()) == 1
        if one_word and hides(category, value) and not sendable(category, value):
            words.setdefault(value.strip().casefold(), (value.strip(), value, category))
    # Linking again without the words in lower case, only for the hidden names it could change.
    close = {
        n: c
        for n, c in seen.items()
        if n in hidden and any(w.casefold() in lower for w in n.split())
    }
    for form, (name, category) in names.linked(close, (), stored.values()).items():
        if " " not in form and form not in forms and (name in hidden or name == form):  # shared
            words.setdefault(form.casefold(), (form, name, category))
    words = {w: v for w, v in words.items() if w in lower and w.isalpha() and w not in not_names()}
    doubts: list[list[Unsure]] = [[] for _ in units]
    if words:
        lowered = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, words))})(?!\w)", re.IGNORECASE)
        for i in typed:
            text, hits = texts[i], []
            for m in lowered.finditer(text):
                (start, end), word = m.span(), words.get(m.group().casefold())
                if word is None or m.group() == word[0]:
                    continue  # as the name writes it: the finders decided (B10, C4)
                if any(s.start < end and start < s.end for s in found[i]):
                    continue
                _spelt, name, category = word
                there = occurrence(text, start, end)
                if rules.fixed(category, name) or there in rules.hide_here:
                    hits.append((start, end, name, category))
                    spelling.setdefault(fold(category, m.group()), canon(category, name))
                if not rules.fixed(category, name):  # a locked name is not asked about
                    left, right = _around(text, start, end)
                    name = canon(category, name)
                    doubts[i].append(Unsure(there, start, end, m.group(), name, None, left, right))
            found[i] = _repair(found[i], hits)

    used = _taken(contents)
    by_value: dict[tuple[str, str], str] = {}
    for key, value in stored.items():
        by_value.setdefault((_category_of(key), value), key)
        used.setdefault(_category_of(key), set()).add(int(key.rsplit("_", 1)[1]))
    out = Masked(messages=[], repaired=repaired)

    def placeholder(category: str, value: str) -> str:
        value = canon(category, value)
        pair = (category, value)
        if pair not in by_value:
            taken = used.setdefault(category, set())
            n = 1
            while n in taken:
                n += 1
            taken.add(n)
            by_value[pair] = f"{category}_{n}"
            out.new[by_value[pair]] = value
        return by_value[pair]

    # The new message's values are numbered first, in the order the person wrote them. A value
    # sent as it is keeps its number free, so the others do not change when the person chooses.
    if first:
        typed = next((n for n in reversed(range(len(texts))) if first in texts[n]), None)
        for span in found[typed] if typed is not None else spans_of(Part(first), more):
            first = texts[typed] if typed is not None else first
            value = first[span.start : span.end]
            if span.category == "AGE":
                continue
            if not sendable(span.category, value):
                placeholder(span.category, value)
            elif (span.category, canon(span.category, value)) not in by_value:
                taken = used.setdefault(span.category, set())
                n = 1
                while n in taken:
                    n += 1
                taken.add(n)

    counted: set[str] = set()
    sent_seen: set[tuple[str, str]] = set()
    masked_contents = [""] * len(contents)
    for (index, part), spans, unsure in zip(units, found, doubts, strict=True):
        text, before = part.text, len(out.found)
        pieces: list[str] = []
        last = 0
        for span in spans:
            pieces.append(text[last : span.start])
            value = text[span.start : span.end]
            if span.category == "AGE":
                pieces.append(generalised_age(value))
                out.counts["AGE"] += 1
                out.found.append(Found(index, span.start, span.end, "AGE", value, None, "age"))
            elif sendable(span.category, value):
                pieces.append(value)
                if (span.category, value.casefold()) not in sent_seen:
                    sent_seen.add((span.category, value.casefold()))
                    out.sent[span.category] += 1
                out.found.append(
                    Found(index, span.start, span.end, span.category, value, None, "sent")
                )
            else:
                key = placeholder(span.category, value)
                out.table[key] = canon(span.category, value)
                if key not in counted:
                    counted.add(key)
                    out.counts[span.category] += 1
                pieces.append(f"[{key}]")
                out.found.append(
                    Found(index, span.start, span.end, span.category, value, key, "hidden")
                )
            last = span.end
        pieces.append(text[last:])
        sent = "".join(pieces)
        if _written_otherwise(_PLACEHOLDER.sub("\0", sent), checked):
            raise Leak("a hidden value is still in the request")
        masked_contents[index] += sent
        keys = {(f.start, f.end): f.key for f in out.found[before:]}
        unsure = [replace(u, key=keys.get((u.start, u.end))) for u in unsure]
        out.parts.append(MaskedPart(part, index, sent, out.found[before:], unsure))

    if masked_contents == contents:
        out.messages = [dict(m) for m in messages]
        return out
    out.messages = [{**m, "content": c} for m, c in zip(messages, masked_contents, strict=True)]
    if out.table and instruct:
        if out.messages and out.messages[0].get("role") == "system":
            head = out.messages[0]
            out.messages[0] = {**head, "content": f"{head['content']}\n\n{INSTRUCTION}"}
        else:
            out.messages.insert(0, {"role": "system", "content": INSTRUCTION})
    return out
