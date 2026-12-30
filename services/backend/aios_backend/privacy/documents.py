"""Private details in a document's text (Document masking specs v1.0, B3, B5): what typed text is
searched for, plus every cell of a sheet's column whose header names a private detail.

Every kind is found, also the ones switched off: which are hidden is decided when a question is
asked (B6). All on this computer; nothing is logged.
"""

import re

from aios_backend.privacy import detect, entities, rules

# Raise it when the patterns, the column rule or the rules around them change: every document is
# then checked again before it may leave (B5).
RULES = "1"


SHEETS = ("Excel", "Table")  # kinds of document whose text is rows of cells


def version() -> str:
    """What finds the private details now: the rules and the names model."""
    return f"{RULES}/{entities.version()}"


# What a column's header means, tried in this order ("Email address" is no street address).
_HEADERS = [
    (kind, re.compile(rf"(?i)(?:{words})"))
    for kind, words in (
        ("PASSWORD", r"(?:.*[ _-])?(?:password|passwd|pwd|passcode|passphrase|pin|pin code)"),
        ("SECRET", r"(?:.*[ _-])?(?:api[ _-]?key|token|secret|secret key|private key)"),
        ("EMAIL", r"(?:.*[ _-])?(?:e-?mail|pec|posta elettronica)(?: address(?:es)?)?"),
        ("IP_ADDRESS", r"ip(?: address)?|indirizzo ip"),
        ("IBAN", r"(?:.*[ _-])?iban"),
        (
            "PHONE",
            r"(?:.*[ _-])?(?:phone|telephone|mobile|cell|tel\.?|fax|telefono|cellulare)"
            r"(?: (?:no\.?|number|numero))?",
        ),
        (
            "BANK_ACCOUNT",
            r"(?:bank )?account (?:no\.?|number)|bank account|swift|bic|(?:n\.? )?conto(?: corrente)?",
        ),
        (
            "CARD",
            r"(?:credit |payment )?card(?: (?:no\.?|number))?|(?:numero )?carta(?: di credito)?",
        ),
        (
            "ID_NUMBER",
            r"ssn|social security(?: number)?|passport(?: (?:no\.?|number))?|passaporto|"
            r"national id|id (?:no\.?|number)|tax id|codice fiscale|c\.?f\.?|"
            r"(?:driving )?licen[cs]e (?:no\.?|number)|patente|carta d'identit[àa]",
        ),
        (
            "DATE_OF_BIRTH",
            r"date of birth|birth ?date|birthday|dob|born|data di nascita|nat[oa] il",
        ),
        ("ADDRESS", r"(?:(?:home|street|postal|billing) )?address|indirizzo|residenza"),
        (
            "PERSON",
            r"contact(?: (?:person|name))?|(?:full|first|last|middle|employee|customer|client|"
            r"patient|manager|owner)[ _-]?name|surname|account holder|employee|beneficiary|"
            r"nome e cognome|cognome(?: e nome)?|nominativo|referente|contatto|dipendente|"
            r"intestatario|beneficiario|paziente",
        ),
    )
]
# A person's name only beside another private column: a price list has a "Name" column too.
_BARE_NAME = re.compile(r"(?i)name|nome")
# A row as the reader writes it: "Asset: LT-017; Warranty until: 2027-06-01".
_CELL = re.compile(r"(?:^|(?<=; ))(?P<h>[^:;\n]{1,60}): (?P<v>.*?)(?=; [^:;\n]{1,60}: |$)", re.M)


def _kind(header: str) -> str | None:
    name = " ".join(header.split())
    return next((kind for kind, words in _HEADERS if words.fullmatch(name)), None)


def columns(text: str) -> list[tuple[int, int, str]]:
    """The cells of private columns in the rows of a sheet: (start, end, kind)."""
    out: list[tuple[int, int, str]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        cells = [(m, _kind(m.group("h"))) for m in _CELL.finditer(line)]
        private = any(kind for _, kind in cells)
        for m, kind in cells:
            if kind is None and private and _BARE_NAME.fullmatch(m.group("h").strip()):
                kind = "PERSON"
            if kind is not None and m.group("v").strip():
                out.append((offset + m.start("v"), offset + m.end("v"), kind))
        offset += len(line)
    return out


def find(text: str, sheet: bool = False) -> list[tuple[int, int, str]]:
    """Every private detail in a piece of a document, in order, none overlapping. ``sheet``: the
    piece is rows of a sheet. Raises when the names model cannot run: the document is then not
    checked, and stays on this computer."""
    spans = detect.find(text, entities=rules.ENTITIES)
    found = [(s.start, s.end, s.category) for s in spans if s.category != "AGE"]
    if sheet:
        cells = columns(text)
        # The whole cell, unless a password or key was found in it: that stays what it is.
        locked = [f for f in found if f[2] in rules.LOCKED]
        cells = [c for c in cells if not _overlaps(c, locked)]
        found = [f for f in found if not _overlaps(f, cells)] + cells
    return sorted(found)


def one_word_names(text: str, found: dict[str, str]) -> tuple[tuple[int, int, str], ...]:
    """Where the one-word names found in a file (value -> kind) stand in a piece of it. Longer
    values are looked for by themselves; masking hides a one-word name only where it is told it
    stands (B10), and a file keeps its values without their places."""
    out: list[tuple[int, int, str]] = []
    for kind in detect.ENTITY_CATEGORIES:
        names = [v for v, k in found.items() if k == kind and len(v.split()) == 1]
        if (pattern := detect.word_list(names, cased=True)) is not None:
            out += [(m.start(), m.end(), kind) for m in pattern.finditer(text)]
    return tuple(sorted(out))


def _overlaps(one: tuple[int, int, str], others: list[tuple[int, int, str]]) -> bool:
    return any(one[0] < end and one[1] > start for start, end, _ in others)
