"""Placeholders in, real values back (prompt masking, spec sections 4 and 7).

``mask`` replaces private details in every message of one request with numbered placeholders
([EMAIL_1], [EMAIL_2], ...): the same value gets the same placeholder in every message, and every
copy of a value found once is hidden too. A conversation keeps its table (``table``: placeholder ->
value, stored encrypted with it by chat), so a name keeps its placeholder from one message to the
next and what Review shows is what is sent. The table is never logged or sent anywhere. Values the
person chose to send (``Policy.send``) go as they are. ``restore`` and ``stream`` put the values
back in the answer.
"""

import re
from collections import Counter
from dataclasses import dataclass, field

import aios_backend.privacy.rules as rules_module
from aios_backend.privacy import names
from aios_backend.privacy.detect import CATEGORIES, ENTITY_CATEGORIES, Span, find, generalised_age
from aios_backend.privacy.rules import Policy, switched_off

INSTRUCTION = (
    "The text contains placeholders in square brackets, such as [PERSON_1]. "
    "Keep every placeholder exactly as written. Do not guess the real values."
)

_NAMES = "|".join(CATEGORIES)
# A placeholder as a model may write it back: with or without brackets, in any case.
_PLACEHOLDER = re.compile(rf"\[?\b({_NAMES})_(\d+)\b\]?", re.IGNORECASE)
# The longest a placeholder can be, with its brackets ([DATE_OF_BIRTH_123] and some room).
HOLD = 30
# Where letter case makes another value: two such values never share a placeholder.
CASED = frozenset({"PASSWORD", "SECRET", "URL"})


@dataclass(frozen=True)
class Found:
    """One private detail found in one message: where, what kind, and what happens to it."""

    message: int  # index in the request's messages
    start: int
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

    def restore(self, text: str) -> str:
        """Placeholders this request made become their values again; any other placeholder-like
        text (unknown, or typed by the person) is left exactly as written."""
        if not self.table:
            return text

        def put_back(m: re.Match[str]) -> str:
            key = f"{m.group(1).upper()}_{m.group(2)}"
            return self.table.get(key, m.group(0))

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
        return self._masked.restore(text[:cut])

    def flush(self) -> str:
        text, self._held = self._held, ""
        return self._masked.restore(text)


def _taken(texts: list[str]) -> dict[str, set[int]]:
    """Placeholder numbers already present in the person's own text, so ours never collide."""
    used: dict[str, set[int]] = {}
    for text in texts:
        for m in _PLACEHOLDER.finditer(text):
            used.setdefault(m.group(1).upper(), set()).add(int(m.group(2)))
    return used


def _category_of(key: str) -> str:
    return key.rsplit("_", 1)[0]


def mask(
    messages: list[dict[str, str]],
    rules: Policy | None = None,
    *,
    instruct: bool = True,
    table: dict[str, str] | None = None,
    first: str | None = None,
) -> Masked:
    """Mask every message of one request. With nothing to hide, the messages are returned as
    they are and no instruction is added. ``rules``: switched-off categories, the word lists and
    the values to send as they are (default: everything masked). ``instruct``: tell the model to
    keep placeholders (a chat model; a video prompt gets no instruction). ``table``: placeholders
    the conversation already gave (kept). ``first``: the person's new message; its new values are
    numbered first, so Review (which shows that message alone) numbers them as the send does."""
    rules = rules or Policy()
    entities = rules_module.ENTITIES
    if not rules_module.ENABLED:
        # Switched off by the operator (operator.json): passwords, secrets and what the
        # organisation locked are still hidden; names need no entity model then.
        rules, entities = switched_off(rules), None
    contents = [str(m.get("content", "")) for m in messages]
    send = {v.strip().casefold() for v in rules.send if v.strip()}
    stored = {k: v for k, v in (table or {}).items() if _category_of(k) in CATEGORIES}
    # The spelling a placeholder stands for: the first one seen of a value, whatever its case
    # (outside ``CASED``), and for a linked form ("Ms Bianchi") the full name (B9). The answer
    # gets it back.
    spelling: dict[tuple[str, str], str] = {}

    def fold(category: str, value: str) -> tuple[str, str]:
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

    def spans_of(text: str, known: dict[str, str]) -> list[Span]:
        return find(
            text,
            hide=rules.hide,
            allow=rules.allow,
            off=rules.off,
            entities=entities_of if entities is not None else None,
            health=rules.health,
            known=known,
            keep=rules.locked,
            org_hide=rules.org_hide,
            light_off=rules.light_off,
        )

    # What the conversation already hides is found wherever it appears; so is every value found
    # once in this request (a second pass), so no copy of it goes out, and every form of a name
    # (B9). A single word only the entity model found is hidden where it stands (B10).
    seen = {v: _category_of(k) for k, v in stored.items()}
    known = {v: c for v, c in seen.items() if not sendable(c, v)}
    found = [spans_of(text, known) for text in contents]
    for text, spans in zip(contents, found, strict=True):
        for span in spans:
            if span.category != "AGE":
                seen.setdefault(text[span.start : span.end], span.category)
    # The conversation's own values keep their placeholder (voice R6); a value first found in
    # this request may be a form of a name and get that name's.
    for key, value in stored.items():
        spelling.setdefault(fold(_category_of(key), value), value)
    forms = names.linked(seen, contents, stored.values())
    for form, (name, category) in forms.items():
        spelling.setdefault(fold(category, form), canon(category, name))
    for value, category in seen.items():
        spelling.setdefault(fold(category, value), value)
    more = dict(known)
    for value, category in (*seen.items(), *((f, c) for f, (_n, c) in forms.items())):
        lone = category in ENTITY_CATEGORIES and len(value.split()) == 1 and value not in forms
        if not lone and not sendable(category, value):
            more.setdefault(value, category)
    if len(more) > len(known):
        found = [spans_of(text, more) for text in contents]

    used = _taken(contents)
    by_value: dict[tuple[str, str], str] = {}
    for key, value in stored.items():
        by_value.setdefault((_category_of(key), value), key)
        used.setdefault(_category_of(key), set()).add(int(key.rsplit("_", 1)[1]))
    out = Masked(messages=[])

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
        for span in spans_of(first, more):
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
    masked_contents: list[str] = []
    for index, (text, spans) in enumerate(zip(contents, found, strict=True)):
        parts: list[str] = []
        last = 0
        for span in spans:
            parts.append(text[last : span.start])
            value = text[span.start : span.end]
            if span.category == "AGE":
                parts.append(generalised_age(value))
                out.counts["AGE"] += 1
                out.found.append(Found(index, span.start, span.end, "AGE", value, None, "age"))
            elif sendable(span.category, value):
                parts.append(value)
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
                parts.append(f"[{key}]")
                out.found.append(
                    Found(index, span.start, span.end, span.category, value, key, "hidden")
                )
            last = span.end
        parts.append(text[last:])
        masked_contents.append("".join(parts))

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
