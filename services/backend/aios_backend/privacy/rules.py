"""What is masked: the categories switched on, and a workspace's word lists (spec sections 5, 10).

Three groups (AIOS: hiding private details before they reach a cloud AI model):
* always hidden: passwords and PINs, API keys, tokens and private keys (``LOCKED``); never sent;
* hidden by default: names, emails, phones, addresses, bank accounts, cards, ID numbers, dates of
  birth (and web and IP addresses, as before); the person may send one, once or for a conversation;
* not hidden unless switched on (``DEFAULT_OFF``): company names, cities and places, health
  details and ages, because they are usually what the question is about.
The organisation can lock categories on (``ORG_LOCKED``, operator.json) and add its own always-hide
words (``ORG_HIDE``). The always-hide list (client names, codenames) and the never-hide list (public
names a question is about) belong to a workspace.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from aios_backend.privacy import entities
from aios_backend.privacy.detect import CATEGORIES, EntityFinder, always_hidden

# Always masked, whatever Settings say, and never sent.
LOCKED = frozenset({"PASSWORD", "SECRET"})
# Not masked until the person switches them on (Settings with nothing saved yet).
DEFAULT_OFF = frozenset({"COMPANY", "PLACE", "HEALTH", "AGE"})
# A provider whose web search needs names (Perplexity): new names, companies and places go as they
# are. A value the conversation already hides keeps its placeholder there too, so moving a
# conversation to Perplexity never sends what an earlier model was not sent.
LIGHT_RULE_OFF = frozenset({"PERSON", "COMPANY", "PLACE"})
# Categories a person can switch: every placeholder category, plus AGE (generalised).
SWITCHABLE = (*CATEGORIES, "AGE")


# The local-model health check (layer D): never, for Restricted projects only (the default), or
# for every project. It is slower (one local answer per message), so it is not on everywhere.
HEALTH_CHECK_MODES = ("off", "restricted", "all")


@dataclass(frozen=True)
class Policy:
    off: frozenset[str] = frozenset()
    hide: tuple[str, ...] = ()
    allow: tuple[str, ...] = ()
    # Health details the local model found in this request (layer D), masked as HEALTH.
    health: tuple[str, ...] = ()
    # Values the person chose to send as they are (this time, or always in this conversation).
    send: tuple[str, ...] = ()
    # Copies of a hidden name typed in lower case the person chose to hide (``occurrence``).
    hide_here: tuple[str, ...] = ()
    # Categories that are never switched off, never dropped by the never-hide list and never sent.
    locked: frozenset[str] = LOCKED
    # The organisation's always-hide words (operator.json): like ``locked``, never dropped by the
    # never-hide list, a switched-off category or the person's choice to send.
    org_hide: tuple[str, ...] = ()
    # Categories off for new values only (Perplexity's lighter rule, ``LIGHT_RULE_OFF``).
    light_off: frozenset[str] = frozenset()

    def fixed(self, category: str, value: str) -> bool:
        """True when this find is always hidden: a locked category, one of the organisation's
        words, or a web address with a password in it."""
        return (
            category in self.locked
            or (
                category == "TERM"
                and value.strip().casefold() in {w.strip().casefold() for w in self.org_hide}
            )
            or always_hidden(category, value)
        )


def policy(
    off: Iterable[str] = (),
    hide: Iterable[str] = (),
    allow: Iterable[str] = (),
    health: Iterable[str] = (),
    send: Iterable[str] = (),
    *,
    light_off: Iterable[str] = (),
    hide_here: Iterable[str] = (),
) -> Policy:
    """A policy from stored settings; unknown or locked categories in ``off`` are ignored. The
    organisation's locked categories and always-hide words (operator.json) are added here."""
    locked = LOCKED | ORG_LOCKED
    return Policy(
        off=frozenset(c for c in off if c in SWITCHABLE and c not in locked),
        hide=tuple(hide),
        allow=tuple(allow),
        health=tuple(health),
        send=tuple(send),
        hide_here=tuple(hide_here),
        locked=locked,
        org_hide=tuple(ORG_HIDE),
        light_off=frozenset(c for c in light_off if c in SWITCHABLE and c not in locked),
    )


def switched_off(rules: Policy) -> Policy:
    """The policy when an operator switched prompt masking off (``ENABLED``): only what is always
    hidden stays hidden (passwords, secrets, what the organisation locked and its words)."""
    return Policy(
        off=frozenset(c for c in SWITCHABLE if c not in rules.locked),
        locked=rules.locked,
        org_hide=rules.org_hide,
    )


def health_check_applies(mode: str, classification: str | None) -> bool:
    return mode == "all" or (mode == "restricted" and classification == "restricted")


# The whole feature: off only when an operator wrote ``"prompt_masking": false`` in
# operator.json (set at backend start-up from ``Settings.prompt_masking``). Even then passwords,
# secrets and what the organisation locked are hidden (``switched_off``).
ENABLED = True
# What the organisation fixed in operator.json (set at start-up): categories nobody can switch
# off or send, and words always hidden.
ORG_LOCKED: frozenset[str] = frozenset()
ORG_HIDE: tuple[str, ...] = ()
# Off when the organisation keeps every document on this computer (Document masking specs C13).
LINKED_DOCUMENTS = True


def documents_locked() -> bool:
    """True: no document leaves. Also with masking switched off, when nothing would be hidden."""
    return not (LINKED_DOCUMENTS and ENABLED)


# Layer B: the entity model for names, companies and places (``entities``, spaCy's multilingual
# WikiNER model, on this computer). Tests may swap it for a stand-in.
ENTITIES: EntityFinder | None = entities.find
