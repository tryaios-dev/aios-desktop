"""Layer B of prompt masking: names, companies and places from context, on this computer.

Two models. ``privaite`` finds more names with fewer mistakes and is the one used once the person
has downloaded it. Until then, and if its files are damaged, spaCy does the work as before. While
privaite is in use spaCy goes on reading the same text for a while as a check (``_compare``): what
only it finds is counted in the log, never hidden or written down, so a drop shows.

spaCy's model is the multilingual WikiNER model ``xx_ent_wiki_sm`` (MIT, about 40 MB, English,
Italian and other languages). Measured on 2 December 2026 against the English-only model, it found
every name, company and place in a small English and Italian set where the English model missed
some and read Italian phrases as names; about 6 ms per sentence on the 8 GB laptop. The Italian
``it_core_news`` models are CC BY-NC-SA (no commercial use) and are not used.

Countries are kept (spec section 10); so are code identifiers (send_email, user.name), which the
model sometimes reads as names.
"""

import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

import psutil

from aios_backend.library.meaning import complete
from aios_backend.privacy import privaite
from aios_backend.privacy.detect import ENTITY_CATEGORIES, LEGAL_FORM
from aios_common.logging import get_logger, log_event

log = get_logger("privacy")

LABELS = {"PER": "PERSON", "ORG": "COMPANY", "LOC": "PLACE"}

# Countries stay in the text: the answer often needs them and they rarely identify anyone.
COUNTRIES = frozenset(
    c.casefold()
    for c in (
        # English
        "Afghanistan", "Albania", "Algeria", "Argentina", "Armenia", "Australia", "Austria",
        "Azerbaijan", "Bahrain", "Bangladesh", "Belarus", "Belgium", "Bolivia", "Bosnia",
        "Brazil", "Bulgaria", "Cambodia", "Cameroon", "Canada", "Chile", "China", "Colombia",
        "Croatia", "Cuba", "Cyprus", "Czechia", "Czech Republic", "Denmark", "Ecuador", "Egypt",
        "England", "Estonia", "Ethiopia", "Europe", "Finland", "France", "Georgia", "Germany",
        "Ghana", "Greece", "Hungary", "Iceland", "India", "Indonesia", "Iran", "Iraq", "Ireland",
        "Israel", "Italy", "Japan", "Jordan", "Kazakhstan", "Kenya", "Kuwait", "Latvia",
        "Lebanon", "Libya", "Lithuania", "Luxembourg", "Malaysia", "Malta", "Mexico", "Moldova",
        "Monaco", "Morocco", "Nepal", "Netherlands", "New Zealand", "Nigeria", "North Korea",
        "Norway", "Oman", "Pakistan", "Palestine", "Panama", "Paraguay", "Peru", "Philippines",
        "Poland", "Portugal", "Qatar", "Romania", "Russia", "San Marino", "Saudi Arabia",
        "Scotland", "Serbia", "Singapore", "Slovakia", "Slovenia", "South Africa", "South Korea",
        "Korea", "Spain", "Sri Lanka", "Sudan", "Sweden", "Switzerland", "Syria", "Taiwan",
        "Tanzania", "Thailand", "Tunisia", "Turkey", "Türkiye", "Uganda", "Ukraine",
        "United Arab Emirates", "UAE", "United Kingdom", "UK", "Britain", "Great Britain",
        "United States", "United States of America", "USA", "US", "America", "Uruguay",
        "Uzbekistan", "Vatican", "Venezuela", "Vietnam", "Wales", "Yemen", "Zambia", "Zimbabwe",
        "European Union", "EU",
        # Italian
        "Italia", "Francia", "Germania", "Spagna", "Svizzera", "Austria", "Belgio", "Paesi Bassi",
        "Olanda", "Regno Unito", "Inghilterra", "Irlanda", "Portogallo", "Grecia", "Romania",
        "Polonia", "Ungheria", "Croazia", "Slovenia", "Svezia", "Norvegia", "Danimarca",
        "Finlandia", "Stati Uniti", "Stati Uniti d'America", "Cina", "Giappone", "India",
        "Pakistan", "Russia", "Ucraina", "Turchia", "Egitto", "Marocco", "Tunisia", "Brasile",
        "Argentina", "Messico", "Canada", "Australia", "Europa", "Unione Europea",
    )
)  # fmt: skip

_CODE = re.compile(r"[_=()<>{}\[\]/\\]|\.\w")

# Words a message often starts with, capitalised, that the model can read as a name ("Keep this
# short", "Scrivi a Marco"): never a name on their own. Plus spaCy's English and Italian stop words.
_COMMON = frozenset(
    w.casefold()
    for w in (
        "keep", "write", "send", "tell", "ask", "please", "make", "draft", "summarise",
        "summarize", "explain", "translate", "check", "find", "give", "show", "list", "create",
        "reply", "call", "email", "mail", "read", "compare", "help", "thanks", "thank", "hi",
        "hello", "dear", "note", "fix", "add", "remove", "update", "review", "plan", "use",
        "scrivi", "invia", "manda", "dimmi", "spiega", "traduci", "riassumi", "controlla", "crea",
        "rispondi", "ciao", "grazie", "gentile", "caro", "cara", "aggiungi", "rivedi",
        # days and months, English and Italian (also with a plural s)
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "mondays", "tuesdays", "wednesdays", "thursdays", "fridays", "saturdays", "sundays",
        "january", "february", "march", "april", "may", "june", "july", "august", "september",
        "october", "november", "december",
        "lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica",
        "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
        "settembre", "ottobre", "novembre", "dicembre",
        # the names of private details, which the model can read as a company ("IBAN IT60...")
        "iban", "swift", "bic", "pin", "ssn", "cnic", "cvv", "cvc", "otp", "url", "ip", "api",
        "id", "dob", "email", "e-mail", "phone", "password", "pwd", "passcode", "token", "nif",
        "vat", "iva", "p.iva", "cf", "codice fiscale", "partita iva", "tel", "cell", "fax",
        # short forms of work chat, which privaite can read as names
        "eod", "eom", "eow", "oof", "ttyl", "lmao", "fyi", "ty", "mon", "tue", "tues", "wed",
        "thurs", "fri", "emea", "latam",
    )
)  # fmt: skip


@cache
def not_names() -> frozenset[str]:
    """Read when the first find is checked, not at import: importing spaCy holds Python's lock
    for seconds (94 s with the model on a fresh install while the antivirus scanned them), and
    the backend imports this module before it starts."""
    try:
        from spacy.lang.en.stop_words import STOP_WORDS as EN
        from spacy.lang.it.stop_words import STOP_WORDS as IT
    except ImportError:
        return _COMMON
    return _COMMON | frozenset(w.casefold() for w in (*EN, *IT))


def _keep(text: str, category: str, spacy: bool = True) -> bool:
    """False for finds that are not private details: countries, code, lower-case words, and a
    single common word ("Keep", "Scrivi") the model read as a name. A legal form is not code
    (Rossi Industriale S.p.A., Kjærgaard & Søn A/S). privaite (``spacy`` False) needs less: it
    knows a name typed in lower case ("call maria"), and stop words that are also names."""
    if _CODE.search(LEGAL_FORM.sub("", text)):
        return False
    if (spacy or category != "PERSON") and not any(c.isupper() for c in text):
        return False
    words, common = text.split(), not_names() if spacy else _COMMON
    if len(words) == 1 and words[0].strip(".,;:!?'\"").casefold() in common:
        return False
    if text.strip().casefold() in common:
        return False
    return not (category == "PLACE" and text.strip().casefold() in COUNTRIES)


_lock = threading.Lock()
_model: Any = None  # spaCy's
_folder: Path | None = None  # privaite's files, once they are all there (``use_folder``)
_privaite: Callable[[str], list[tuple[int, int, str]]] | None = None  # opened on first use
# Both models together take about 800 MB, against 450 for privaite alone (measured): too much
# beside the local AI on an 8 GB computer, which runs without the comparison.
COMPARE = psutil.virtual_memory().total >= 12 * 1024**3


def _load() -> Any:
    global _model
    with _lock:
        if _model is None:
            import xx_ent_wiki_sm

            _model = xx_ent_wiki_sm.load()
            log_event(log, "entity_model_loaded")
        return _model


# The model reads at most this many characters at a time (spaCy refuses a text longer than its
# ``max_length``, one million by default); a longer text is read in pieces cut at a line or a space.
CHUNK = 100_000
# The finds for the texts read last: a conversation's history goes out again with every message.
CACHE = 256
_cache: "OrderedDict[tuple[str, str], tuple[tuple[int, int, str], ...]]" = OrderedDict()


def _pieces(text: str, size: int) -> Iterator[tuple[int, str]]:
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(text.rfind("\n", start, end), text.rfind(" ", start, end))
            if cut > start:
                end = cut + 1
        yield start, text[start:end]
        start = end


def _spacy(text: str) -> Iterator[tuple[int, int, str]]:
    model = _load()
    size = max(1, min(CHUNK, model.max_length))
    for offset, piece in _pieces(text, size):
        for ent in model(piece).ents:
            category = LABELS.get(ent.label_)
            if category is not None and _keep(ent.text, category):
                yield offset + ent.start_char, offset + ent.end_char, category


def _read(text: str) -> tuple[tuple[int, int, str], ...]:
    reader = _open()
    if reader is None:
        return tuple(_spacy(text))
    found = tuple(
        (offset + start, offset + end, category)
        for offset, piece in _pieces(text, CHUNK)
        for start, end, category in reader(piece)
        if category not in ENTITY_CATEGORIES or _keep(piece[start:end], category, spacy=False)
    )
    _compare(text, found)
    return found


def _compare(text: str, found: tuple[tuple[int, int, str], ...]) -> None:
    """How many people's names both models found, and how many only one did: counts only. Never
    in the way: spaCy is not loaded for it here, and its failing stops nothing."""
    if not COMPARE or _model is None:
        return
    try:
        ours = [(s, e) for s, e, c in found if c == "PERSON"]
        theirs = [(s, e) for s, e, c in _spacy(text) if c == "PERSON"]
    except Exception as exc:
        log_event(log, "names_compare_failed", error_code=type(exc).__name__)
        return
    if not ours and not theirs:
        return

    def alone(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> int:
        return sum(all(e <= s2 or s >= e2 for s2, e2 in b) for s, e in a)

    only = alone(ours, theirs)
    log_event(
        log,
        "names_compared",
        both=len(ours) - only,
        only_privaite=only,
        only_spacy=alone(theirs, ours),
    )


def find(text: str) -> Iterator[tuple[int, int, str]]:
    """(start, end, category) for the names, companies and places in ``text``, and with privaite
    also street addresses and dates of birth.
    Raises if the model cannot be loaded: masking then fails closed and nothing is sent."""
    if not text.strip():
        return
    key = (version(), text)
    with _lock:
        found = _cache.get(key)
        if found is not None:
            _cache.move_to_end(key)
    if found is None:
        found = _read(text)
        with _lock:
            _cache[key] = found
            while len(_cache) > CACHE:
                _cache.popitem(last=False)
    yield from found


def use_folder(models_dir: Path | None) -> None:
    """Read with privaite if its files are in the models folder (start-up, after its download),
    else with spaCy."""
    global _folder, _privaite
    folder = models_dir / privaite.FOLDER if models_dir is not None else None
    with _lock:
        _folder = folder if folder is not None and complete(folder, privaite.FILES) else None
        _privaite = None


def _open() -> Callable[[str], list[tuple[int, int, str]]] | None:
    """privaite, opened on first use so no text is read by spaCy only because it was still
    loading. None: not downloaded, or a damaged file (spaCy carries on)."""
    global _folder, _privaite
    with _lock:
        if _privaite is None and _folder is not None:
            try:
                _privaite = privaite.Privaite(_folder)
                log_event(log, "names_model_loaded")
            except Exception as exc:
                _folder = None
                log_event(log, "names_model_unusable", error_code=type(exc).__name__)
        return _privaite


def version() -> str:
    """Which names model reads now."""
    return "spacy-xx_ent_wiki_sm-3.8.0" if _folder is None else privaite.MODEL


def warm() -> None:
    """Load the models ahead of the first message (in the background: see ``warm_soon``): spaCy's
    only when it is needed, alone or to compare."""
    try:
        if _open() is None or COMPARE:
            _load()
        not_names()
    except Exception:
        log_event(log, "entity_model_unavailable")


_warming: threading.Thread | None = None
_warming_lock = threading.Lock()


def warm_soon(when: Callable[[], bool] = lambda: True) -> None:
    """Load the model in a background thread if ``when()`` (asked in that thread), unless it is
    loaded or loading already. Loading holds Python's lock about a second at a time, so
    backend.exe starts it only after READY, and only with a cloud model linked."""
    global _warming

    def run() -> None:
        if when():
            warm()

    with _warming_lock:
        if _model is not None or (_warming is not None and _warming.is_alive()):
            return
        _warming = threading.Thread(target=run, name="aios-masking-warm", daemon=True)
        _warming.start()


FINDER: Callable[[str], Iterator[tuple[int, int, str]]] = find
