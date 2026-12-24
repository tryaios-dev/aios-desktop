"""Finding private details in text, all on this computer (prompt masking, spec section 6).

Layer A, patterns and validators: numbers that carry their own check (IBAN mod-97, card Luhn) are
only reported when the check passes, so an order number is not hidden. Layer C, the always-hide
list: exact, case-insensitive words the organisation always hides. Layer B, names, companies and
places from context, comes from an entity model passed as ``entities`` (see ``entities.py``).
Health details come from a term list here; the meaning-based local-model check (layer D) passes
its finds in as extra health words.
"""

import math
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache

# Earlier tiers win where two finds overlap (spec section 6): secrets and passwords > card, IBAN,
# ID > email, phone, URL > always-hide list > entity model. Inside a tier the longer span wins,
# and on a tie the finder listed first.
TIER = {
    "SECRET": 0,
    "PASSWORD": 0,
    "CARD": 1,
    "IBAN": 1,
    "BANK_ACCOUNT": 1,
    "ID_NUMBER": 1,
    "EMAIL": 2,
    "PHONE": 2,
    "URL": 2,
    "IP_ADDRESS": 2,
    "DATE_OF_BIRTH": 2,
    "ADDRESS": 2,
    "TERM": 3,
    "PERSON": 4,
    "COMPANY": 4,
    "PLACE": 4,
    "HEALTH": 4,
    "AGE": 5,
}
# Every placeholder category, in the order Settings lists them. AGE is generalised, not replaced.
CATEGORIES = tuple(c for c in TIER if c != "AGE")
# Found by the entity model (layer B).
ENTITY_CATEGORIES = ("PERSON", "COMPANY", "PLACE")
# What an entity model may find: also street addresses and dates of birth the patterns miss.
MODEL_CATEGORIES = (*ENTITY_CATEGORIES, "ADDRESS", "DATE_OF_BIRTH")

# An entity model: text -> (start, end, category) with category in MODEL_CATEGORIES.
EntityFinder = Callable[[str], Iterable[tuple[int, int, str]]]


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    category: str
    order: int


# --------------------------------------------------------------------------- secrets
_SECRET_PATTERNS = [
    # A private key, also without its END line (cut off when pasted): up to the END line, a blank
    # line or the end of the text.
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
        r"(?:-----END [A-Z ]*PRIVATE KEY-----|(?=\n[ \t]*\n)|\Z)"
    ),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),  # JWT
    re.compile(r"\bsk-(?:proj-|ant-(?:api\d\d-)?)?[A-Za-z0-9_-]{20,}"),  # OpenAI, Anthropic
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),  # GitHub
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),  # AWS access key
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),  # Google API key
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),  # Slack
    re.compile(r"\bpplx-[A-Za-z0-9]{20,}\b"),  # Perplexity
]
_RANDOM_WORD = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-])")
# An AWS secret access key: 40 characters of base64, with / or + in it.
_AWS_SECRET = re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])")
# A web address with a user name and password in it: never sent, whatever the settings.
_CRED_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@[^\s]+", re.I)

# key = value secrets in settings files and code: api_key = "...", client_secret: ..., TOKEN=...
_KEY_NAMES = (
    r"(?:[A-Za-z0-9]+[_-])*(?:api[_-]?key|apikey|secret(?:[_-]?(?:access[_-]?)?key)?|"
    r"client[_-]?secret|(?:access|auth|refresh|id|session)[_-]?token|token|auth|private[_-]?key)"
)
_KEY_VALUE = re.compile(
    rf"(?i)(?<![A-Za-z0-9]){_KEY_NAMES}[\"']?\s*[:=]\s*"
    r"(?:\"(?P<dq>[^\"\s]{8,})\"|'(?P<sq>[^'\s]{8,})'|(?P<v>[A-Za-z0-9_\-./+=~]{8,})(?![\w\[(.]))"
)
_BEARER = re.compile(
    r"(?i)\b(?P<auth>authorization\s*[:=]\s*)?bearer\s+(?P<v>[A-Za-z0-9\-._~+/]{8,}=*)"
)


def _entropy(word: str) -> float:
    counts = {c: word.count(c) for c in set(word)}
    return -sum(n / len(word) * math.log2(n / len(word)) for n in counts.values())


def _mixed(word: str) -> bool:
    return (
        any(c.islower() for c in word)
        and any(c.isupper() for c in word)
        and any(c.isdigit() for c in word)
    )


def _looks_random(word: str) -> bool:
    """A long string of mixed case and digits with high entropy: an unknown key or token. Code
    names (send_email, UPPER_CASE_NAMES) and hex hashes are not this."""
    return _mixed(word) and _entropy(word) > 4.0


def _secrets(text: str) -> Iterator[tuple[int, int, str]]:
    for pattern in _SECRET_PATTERNS:
        for m in pattern.finditer(text):
            yield m.start(), m.end(), "SECRET"
    for m in _RANDOM_WORD.finditer(text):
        if _looks_random(m.group()):
            yield m.start(), m.end(), "SECRET"
    for m in _AWS_SECRET.finditer(text):
        word = m.group()
        if ("/" in word or "+" in word) and _mixed(word) and _entropy(word) > 4.0:
            yield m.start(), m.end(), "SECRET"
    for m in _CRED_URL.finditer(text):
        yield m.start(), m.end(), "URL"
    for m in _KEY_VALUE.finditer(text):
        group = next(g for g in ("dq", "sq", "v") if m.group(g) is not None)
        # Unquoted, a value is only a secret with a digit in it: "token = get_token" is code.
        if group != "v" or any(c.isdigit() for c in m.group(group)):
            yield m.start(group), m.end(group), "SECRET"
    for m in _BEARER.finditer(text):
        if m.group("auth") or any(c.isdigit() for c in m.group("v")):
            yield m.start("v"), m.end("v"), "SECRET"


def always_hidden(category: str, value: str) -> bool:
    """A find that is never sent, whatever its category's settings: a web address with a
    password in it."""
    return category == "URL" and _CRED_URL.fullmatch(value.strip()) is not None


# "password: X", "my password is X.", "the password for the server is X", "password is: X",
# "pass: X", "PIN code: 1234", 'passphrase: "correct horse battery staple"', "la password è X",
# and settings files: any key name that ends in one of them (DB_PASSWORD=X, "smtp_pwd": "X").
_PASSWORD = re.compile(
    r"(?i)\b(?:(?:(?:[a-z0-9]+[_-])*(?:password|passwd|pwd|passcode|passphrase|pin(?:\s+code)?)"
    r"|codice\s+pin)"
    r"(?:\s+(?:for|of|to|per|di|del|della)\s+[^\n:=\"']{1,40}?)?[\"']?\s*"
    r"(?P<sep>is\s*:?|è\s*:?|=|:)"
    r"|pass\s*[:=])\s*"
    r"(?:\"(?P<dq>[^\"\n]{3,100})\"|'(?P<sq>[^'\n]{3,100})'|(?P<v>[^\s\"']{3,}))"
)
# Punctuation that ends the sentence, not the password ("My password is hunter22.").
_TRAILING = ".,;:)]}"
# After "password is" or "PIN is" the rest of the sentence is the password (Voice masking specs
# B8, R7): at most 12 words, up to a full stop, ! or ?, a new line, or a word of this list, which
# also leaves "my password is not working" as written.
_STOP = frozenset("not wrong expired non sbagliata sbagliato scaduta scaduto".split())
_NEXT_WORD = re.compile(r"[ \t]+([^\s\"']+)")
_PASSWORD_WORDS = 12


def _plain(word: str) -> str:
    return word.strip(".,;:!?").casefold()


def _passwords(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _PASSWORD.finditer(text):
        group = next(g for g in ("dq", "sq", "v") if m.group(g) is not None)
        start, end = m.start(group), m.end(group)
        if group == "v":
            if (m.group("sep") or "")[:1].casefold() in ("i", "è"):
                word, words = m.group(group), 1
                if _plain(word) in _STOP:
                    continue
                while (
                    words < _PASSWORD_WORDS
                    and word[-1] not in ".!?"
                    and (w := _NEXT_WORD.match(text, end)) is not None
                    and _plain(w.group(1)) not in _STOP
                ):
                    end, word, words = w.end(), w.group(1), words + 1
            while end - start > 3 and text[end - 1] in _TRAILING:
                end -= 1
        yield start, end, "PASSWORD"


# --------------------------------------------------------------------- numbers with checks
_IBAN = re.compile(r"(?i)\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")


def _iban_ok(value: str) -> bool:
    s = value.replace(" ", "").upper()
    if not 15 <= len(s) <= 34:
        return False
    moved = s[4:] + s[:4]
    digits = "".join(str(int(c, 36)) for c in moved)
    return int(digits) % 97 == 1


_CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")


def _luhn_ok(value: str) -> bool:
    digits = [int(c) for c in value if c.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


_IDS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # US social security number
    re.compile(r"\b[A-Z]{6}\d{2}[A-EHLMPR-T]\d{2}[A-Z]\d{3}[A-Z]\b"),  # Italian codice fiscale
    re.compile(r"\b\d{5}-\d{7}-\d\b"),  # Pakistani CNIC
    re.compile(
        r"(?i)\b(?:passport|passaporto|licen[cs]e|patente)(?:\s+(?:no\.?|number|numero|n\.?))?"
        r"\s*(?:[:#]|is|è)?\s*(?P<v>[A-Z0-9]{6,16})\b"
    ),
]


# Account numbers and SWIFT/BIC codes only next to the words that name them (spec section 5).
_BANK = [
    re.compile(
        r"(?i)\b(?:account|acct|a/c|conto|c/c)(?:\s+(?:no\.?|number|num|n\.?|#))?"
        r"\s*(?:[:#]|is|è)?\s*"
        r"(?P<v>\d[\d -]{4,20}\d)\b"
    ),
    re.compile(
        r"\b(?:SWIFT|BIC)(?:\s+code)?\s*[:#]?\s*(?P<v>[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"
    ),
]


def _checked(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _IBAN.finditer(text):
        # The match can run on into the next words ("IT60... with card"): try it shorter, word by
        # word, until the check passes.
        value = m.group()
        cuts = [len(value), *(i for i in range(len(value) - 1, 14, -1) if value[i] == " ")]
        end = next((c for c in cuts if _iban_ok(value[:c])), None)
        if end is not None:
            yield m.start(), m.start() + end, "IBAN"
    for pattern in _BANK:
        for m in pattern.finditer(text):
            yield m.start("v"), m.end("v"), "BANK_ACCOUNT"
    for pattern in _IDS:
        for m in pattern.finditer(text):
            if "v" in pattern.groupindex:
                if any(c.isdigit() for c in m.group("v")):
                    yield m.start("v"), m.end("v"), "ID_NUMBER"
            else:
                yield m.start(), m.end(), "ID_NUMBER"
    for m in _CARD.finditer(text):
        if _luhn_ok(m.group()):
            yield m.start(), m.end(), "CARD"


# ------------------------------------------------------------------------ contact details
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONES = [
    # International: +39 333 123 4567, +44 7700 900123
    re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .-]?\(?\d{1,4}\)?){2,5}(?!\w)"),
    # Italian landline with its area code: 02 1234 5678, 02 12345678, 06-1234567, (011) 123 4567
    re.compile(r"(?<![\w+.-])\(?0\d{1,4}\)?[ .-]\d{3,4}[ .-]?\d{3,4}(?![\w-]|\.\d)"),
    # Italian mobile: 333 1234567, 333 123 4567, 3331234567
    re.compile(r"(?<![\w+.-])3\d{2}(?:[ .-]?\d{6,7}|[ .-]\d{3}[ .-]\d{3,4})(?![\w-]|\.\d)"),
    # US: (555) 123-4567, 555-123-4567, 555.123.4567
    re.compile(r"(?<![\w+.-])(?:\(\d{3}\)\s?|\d{3}[.-])\d{3}[.-]\d{4}(?![\w-]|\.\d)"),
]
_IPV4 = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|gennaio|febbraio|marzo"
    r"|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)\b"
)
# "born 04/07/1990", "my date of birth is the 12th of July 1985", "born on the 5th of March",
# "nata il 14 marzo 1984" (Voice masking specs B6).
_DOB = re.compile(
    r"(?i)\b(?:born(?:\s+on)?|dob|date\s+of\s+birth|birthday|data\s+di\s+nascita|nat[oa]\s+il)\b"
    r"[:\s]*(?:(?:is|was|è)\s*:?\s*)?(?:(?:the|il)\s+)?"
    r"(?P<v>\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?(?:\s+of)?\s+{_MONTH}(?:,?\s+\d{{4}})?)"
)


def _contacts(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _EMAIL.finditer(text):
        yield m.start(), m.end(), "EMAIL"
    for pattern in _PHONES:
        for m in pattern.finditer(text):
            if 8 <= sum(c.isdigit() for c in m.group()) <= 15:
                yield m.start(), m.end(), "PHONE"
    for m in _IPV4.finditer(text):
        yield m.start(), m.end(), "IP_ADDRESS"
    for m in _DOB.finditer(text):
        yield m.start("v"), m.end("v"), "DATE_OF_BIRTH"
    for pattern in _ADDRESSES:
        for m in pattern.finditer(text):
            yield m.start(), m.end(), "ADDRESS"


# Street addresses: a house number with a street word, English or Italian. Cities need the
# entity model; countries are kept (spec section 10).
_WORD = r"[A-Z][A-Za-zÀ-ÿ'’.-]+"
_STREET_EN = r"(?:Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Lane|Ln\.?|Boulevard|Blvd\.?|Drive|Dr\.?|Way|Square|Court|Ct\.?|Terrace|Close|Crescent)"
_STREET_IT = r"(?:Via|Viale|Piazza|Piazzale|Corso|Largo|Vicolo|Strada|Contrada|Lungomare)"
_ADDRESSES = [
    re.compile(rf"\b\d{{1,5}}[A-Za-z]?\s+(?:{_WORD}\s+){{1,3}}{_STREET_EN}(?!\w)"),
    re.compile(rf"\b{_STREET_IT}\s+(?:{_WORD}\s*){{1,4}},?\s*\d{{1,4}}[A-Za-z]?\b"),
    re.compile(rf"\b\d{{1,4}}[A-Za-z]?,?\s+{_STREET_IT}\s+{_WORD}(?:\s+{_WORD}){{0,3}}"),
]

# Health details from a term list (English and Italian). Meaning-based finds ("my treatment
# ends next month") need the optional local-model check.
_HEALTH_TERMS = (
    # English
    "diabetes", "diabetic", "cancer", "tumour", "tumor", "leukaemia", "leukemia", "chemotherapy",
    "radiotherapy", "hiv", "depression", "depressive disorder", "anxiety disorder",
    "panic disorder", "bipolar", "schizophrenia", "ptsd", "adhd", "autism", "dementia",
    "alzheimer's", "alzheimers", "parkinson's", "parkinsons", "epilepsy", "asthma",
    "hypertension", "heart attack", "heart failure", "hepatitis", "tuberculosis", "multiple sclerosis",
    "pregnant", "pregnancy", "miscarriage", "insulin", "metformin", "antidepressant",
    "antidepressants", "methadone", "dialysis", "chronic kidney disease", "eating disorder",
    "anorexia", "bulimia", "obsessive compulsive disorder", "ocd",
    # Italian
    "diabete", "diabetico", "diabetica", "cancro", "tumore", "leucemia", "chemioterapia",
    "radioterapia", "depressione", "disturbo d'ansia", "attacchi di panico", "bipolare",
    "schizofrenia", "demenza", "epilessia", "asma", "ipertensione", "infarto", "epatite",
    "tubercolosi", "sclerosi multipla", "incinta", "gravidanza", "aborto spontaneo", "insulina",
    "antidepressivo", "antidepressivi", "dialisi", "anoressia", "bulimia",
)  # fmt: skip
_HEALTH = re.compile(
    r"(?i)(?<![\w])(?:"
    + "|".join(sorted((re.escape(t) for t in _HEALTH_TERMS), key=len, reverse=True))
    + r")(?![\w])"
)


# Companies with a legal form (Document masking specs, section 06, "to start"): one to four
# capitalised words before it, "&" or a particle between them (Kjærgaard & Søn A/S).
_LEGAL = (
    r"(?:(?i:s\.p\.a\.?|s\.r\.l\.?)|SpA|SPA|Srl|SRL|GmbH|AG|Ltd\.?|LTD\.?|LLC|ApS|A/S|AB)"
    r"(?![\w/])"
)
LEGAL_FORM = re.compile(rf",?\s+{_LEGAL}$")
_NAME_WORD = r"[A-ZÀ-ÖØ-Þ][\w'’&-]*"
_COMPANY = re.compile(
    rf"(?P<name>{_NAME_WORD}(?:\s+(?:(?:&|and|e|of|di|de|del|della)\s+)?{_NAME_WORD}){{0,3}})"
    rf",?\s+{_LEGAL}"
)
# Capitalised words that start a sentence or a greeting, not a company's name ("The AG").
_LEAD = frozenset(
    "the a an dear to from with and for by il lo la le gli i un una uno spett.le gentile per da "
    "con e presso tra fra".split()
)


def _companies(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _COMPANY.finditer(text):
        words = re.finditer(r"\S+", m.group("name"))
        first = next((w for w in words if w.group().casefold() not in _LEAD), None)
        if first is not None:
            yield m.start("name") + first.start(), m.end(), "COMPANY"


def _health(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _HEALTH.finditer(text):
        yield m.start(), m.end(), "HEALTH"


_AGE = re.compile(r"(?i)\b(?P<n>\d{1,3})\s*(?:-\s*)?(?:years?|yrs?)(?:\s*-\s*|\s+)old\b")


def _ages(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _AGE.finditer(text):
        yield m.start(), m.end(), "AGE"


def generalised_age(phrase: str) -> str:
    """ "34 years old" -> "in their 30s": the model keeps the meaning, not the number."""
    m = _AGE.search(phrase)
    n = int(m.group("n")) if m else 0
    return "under 10" if n < 10 else f"in their {n // 10 * 10}s"


FINDERS: list[Callable[[str], Iterator[tuple[int, int, str]]]] = [
    _secrets,
    _passwords,
    _checked,
    _contacts,
    _companies,
    _health,
    _ages,
]


def _word_list(terms: Iterable[str], cased: bool = False) -> re.Pattern[str] | None:
    """Exact, case-insensitive, whole-word matches of the terms (longest first). ``cased``: only
    as written, capitalised or in capitals (a name that is also a word: Rose, not "a rose")."""
    return _word_pattern(frozenset(terms), cased)


@lru_cache(maxsize=16)  # the same values are looked for in every part of a request
def _word_pattern(terms: frozenset[str], cased: bool) -> re.Pattern[str] | None:
    clean = {t.strip() for t in terms if t.strip()}
    if cased:
        clean = {f for t in clean for f in (t, t.upper(), t[:1].upper() + t[1:].lower())}
    if not clean:
        return None
    words = "|".join(re.escape(t) for t in sorted(clean, key=len, reverse=True))
    return re.compile(("" if cased else "(?i)") + r"(?<![\w])(?:" + words + r")(?![\w])")


def _known_finder(
    pattern: re.Pattern[str], category: str
) -> Callable[[str], Iterator[tuple[int, int, str]]]:
    return lambda t: ((m.start(), m.end(), category) for m in pattern.finditer(t))


def find(
    text: str,
    *,
    hide: Iterable[str] = (),
    allow: Iterable[str] = (),
    off: Iterable[str] = (),
    entities: EntityFinder | None = None,
    health: Iterable[str] = (),
    known: dict[str, str] | None = None,
    keep: Iterable[str] = (),
    org_hide: Iterable[str] = (),
    light_off: Iterable[str] = (),
) -> list[Span]:
    """Non-overlapping spans in text order. Overlaps resolve by tier, then length, then finder.

    ``hide``: words always hidden (the always-hide list, category TERM). ``allow``: words never
    hidden (a find whose text is one of them is dropped, e.g. a public company the question is
    about). ``off``: categories switched off in Settings. ``entities``: an entity model (layer B).
    ``health``: health details the local model found in this request (layer D).
    ``known``: values already found (value -> category); every copy of each is found too, so a
    value seen once is hidden wherever it appears. ``keep``: categories the never-hide list cannot
    drop (passwords and secrets, and what the organisation locked). ``org_hide``: the
    organisation's always-hide words (TERM), which neither ``off`` nor ``allow`` can drop.
    ``light_off``: categories off for new values only (Perplexity's lighter rule): a ``known``
    value of these categories is still found.
    """
    finders: list[tuple[Callable[[str], Iterable[tuple[int, int, str]]], bool]] = [
        (f, False) for f in FINDERS
    ]
    if (hidden := _word_list((*org_hide, *hide))) is not None:
        finders.append(
            (lambda t: ((m.start(), m.end(), "TERM") for m in hidden.finditer(t)), False)
        )
    if (healthy := _word_list(health)) is not None:
        finders.append(
            (lambda t: ((m.start(), m.end(), "HEALTH") for m in healthy.finditer(t)), False)
        )
    if entities is not None:
        finders.append(
            (lambda t: ((s, e, c) for s, e, c in entities(t) if c in MODEL_CATEGORIES), False)
        )
    by_category: dict[str, list[str]] = {}
    for value, category in (known or {}).items():
        if category in TIER:
            by_category.setdefault(category, []).append(value)
    for category, values in by_category.items():
        word = {v for v in values if category in ENTITY_CATEGORIES and v.strip().isalpha()}
        for group, cased in (([v for v in values if v not in word], False), (word, True)):
            if (pattern := _word_list(group, cased)) is not None:
                finders.append((_known_finder(pattern, category), True))
    skip = set(off)
    fresh_skip = set(light_off)
    kept_categories = set(keep)
    allowed = {a.strip().casefold() for a in allow if a.strip()}
    org = {w.strip().casefold() for w in org_hide if w.strip()}

    def fixed(category: str, value: str) -> bool:
        return (
            category in kept_categories
            or (category == "TERM" and value.strip().casefold() in org)
            or always_hidden(category, value)
        )

    found: list[tuple[int, Span]] = []
    for order, (finder, from_known) in enumerate(finders):
        for start, end, category in finder(text):
            if end <= start:
                continue
            value = text[start:end]
            pinned = fixed(category, value)
            if not pinned and (
                category in skip
                or (category in fresh_skip and not from_known)
                or value.strip().casefold() in allowed
            ):
                continue
            # A web address with a password in it outranks everything it overlaps.
            tier = 0 if always_hidden(category, value) else TIER[category]
            found.append((tier, Span(start, end, category, order)))
    found.sort(key=lambda f: (f[0], -(f[1].end - f[1].start), f[1].order, f[1].start))
    kept: list[Span] = []
    for _tier, span in found:
        if all(span.end <= k.start or span.start >= k.end for k in kept):
            kept.append(span)
    return sorted(kept, key=lambda s: s.start)
