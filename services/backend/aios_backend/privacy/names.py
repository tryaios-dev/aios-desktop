"""Linked names (Document masking specs v1.0, B9 and C3 to C5): every form of a known name gets
its placeholder, so the model never reads "Ms Bianchi" next to [PERSON_1].

From a person's name of two words or more ("Sara Bianchi"): the surname alone, the initial with
the surname ("S. Bianchi"), the reversed order ("Bianchi Sara", "Bianchi, Sara") and joined forms
("Sara_Bianchi"). Capitals need no form: known values are found whatever their case, a single word
only as written, capitalised or in capitals. A first name alone is not a form in B9 and initials
alone are too short (C5), so neither is linked, nor a surname that is also a word (C4): a common
word, or one the text writes in lower case ("a rose"). A form two names share keeps a placeholder
of its own, still hidden (C3). A title and a surname the entity model found together ("Mr Greco")
stand for the one name with that surname.
From a company with a legal form: its name without it.

Only a find that looks like a name is linked: on one line, at most four words, all capitalised or
all in capitals. The entity model also reads job titles, headings and sheet cells as names
("Finance Manager", "AHMED KHAN Senior Data", "Notes\nCustomer"); those stay hidden where they
stand, and their words are not spread. A value the conversation already gave a placeholder keeps
it (voice R6), even when it is a form of a name found later.
"""

import re
from collections.abc import Iterable, Mapping

from aios_backend.privacy.detect import LEGAL_FORM
from aios_backend.privacy.entities import not_names

# Words that belong to the surname after them: Maria De Luca, Ludwig van Beethoven, Khalid bin
# Saeed Al-Mansouri.
PARTICLES = frozenset(
    "da dal dalla de dei del della degli di du la le lo van von der den ter ten dos das bin bint "
    "ibn".split()
)
TITLES = frozenset("mr mrs ms miss dr prof sig sig.ra signor signora dott dott.ssa avv ing".split())
_INITIAL = re.compile(r"[A-Z]\.?")
# A word on its own: not part of an email, a file name or a user name (sara.bianchi@, sara_bianchi).
_WORD = re.compile(r"(?<![\w@])(?<!\w[.-])[^\W\d_]+(?![\w@]|[.-]\w)")


def _titled(words: list[str]) -> str | None:
    """ "Mr Greco" -> "Greco"."""
    if len(words) >= 2 and words[0].casefold().rstrip(".") in TITLES:
        return " ".join(words[1:])
    return None


def _person(name: str, lower: set[str]) -> list[str]:
    words = name.split()
    core = [w for w in words if w.casefold() not in PARTICLES]
    shapes = {"upper" if w.isupper() else "title" if w[:1].isupper() else "lower" for w in core}
    if (
        "\n" in name
        or not 2 <= len(words) <= 4
        or shapes not in ({"upper"}, {"title"})
        or _INITIAL.fullmatch(words[0])  # "L. Ferraris" is a form, not a name to make forms of
    ):
        return []
    cut = len(words) - 1
    while cut > 1 and words[cut - 1].casefold() in PARTICLES:
        cut -= 1
    first, surname = words[0], " ".join(words[cut:])
    joined = surname.replace(" ", "")
    forms = [
        f"{first} {surname}",
        f"{first[0]}. {surname}",
        f"{surname} {first}",
        f"{surname}, {first}",
        *(
            f"{a}{sep}{b}"
            for sep in ("", "_", ".", "-")
            for a, b in ((first, joined), (joined, first))
        ),
    ]
    if " " in surname or surname.casefold() not in (not_names() | lower):
        forms.append(surname)
    return forms


def _company(name: str, lower: set[str]) -> list[str]:
    base = LEGAL_FORM.sub("", name).strip()
    if not base or base == name.strip() or base.casefold() in (not_names() | lower):
        return []
    return [base]


def linked(
    names: Mapping[str, str], texts: Iterable[str] = (), fixed: Iterable[str] = ()
) -> dict[str, tuple[str, str]]:
    """``names``: the values found or known -> category; ``texts``: the request, for the words it
    writes in lower case; ``fixed``: values the conversation already gave a placeholder. Returns
    form -> (the value it stands for, category). A form two values share stands for itself."""
    kept = {v.strip().casefold() for v in fixed}
    lower = {w for t in texts for w in _WORD.findall(t) if w.islower()}
    owners: dict[str, set[str]] = {}
    first: dict[str, tuple[str, str, str]] = {}
    titled: list[tuple[str, str]] = []
    for name, category in names.items():
        words = name.split()
        if category == "PERSON" and (surname := _titled(words)) is not None:
            titled.append((name, surname))
            continue
        if category == "PERSON":
            forms = _person(name, lower)
        elif category == "COMPANY":
            forms = _company(name, lower)
        else:
            forms = []
        for form in forms:
            key = form.casefold()
            if key in kept or key == name.strip().casefold():
                continue
            owners.setdefault(key, set()).add(name.strip().casefold())
            first.setdefault(key, (form, name, category))
    out = {
        form: (name if len(owners[key]) == 1 else form, category)
        for key, (form, name, category) in first.items()
    }
    for name, surname in titled:
        key = surname.casefold()
        if len(owners.get(key, ())) == 1 and name.strip().casefold() not in kept:
            out[name] = (first[key][1], "PERSON")
    return out
