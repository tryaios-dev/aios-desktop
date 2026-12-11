"""The web search services a person can link, and what each costs (no HTTP).

Light on purpose, like ``aios_backend.linked_config``: settings, resources and chat read these
facts without loading the HTTP client. A service is linked exactly while its key is in the OS key
store (``linked_config.store_key``, invariant 3); AIOS uses one service at a time.

Prices are each service's list price, checked on the dates below; the amounts AIOS shows are its
estimate, and the service's bill is the real figure. The monthly limit includes the free part, so
the smallest choice costs nothing.

Security-relevant path: every change here needs the technical reviewer (.github/CODEOWNERS, B-01).
"""

from dataclasses import dataclass
from typing import Literal

Currency = Literal["EUR", "USD"]


@dataclass(frozen=True)
class Language:
    code: str  # what the service takes: Staan's ``market``, Brave's ``search_lang``
    name: str  # what the person reads


@dataclass(frozen=True)
class Service:
    id: str  # the id the Resources page uses, also the allowlist row ``linked-<id>``
    name: str
    company: str
    host: str
    currency: Currency
    price: float  # one search with page text, at list price
    free: float  # what the service gives free each month, in ``currency``
    limits: tuple[float, ...]  # the monthly limits a person can choose, the first is ``free``
    languages: tuple[Language, ...]
    default_language: str
    checked: str  # when the prices and languages were read from the service's own pages


_ENGLISH = (
    ("au", "Australia"),
    ("ca", "Canada"),
    ("fr", "France"),
    ("in", "India"),
    ("ie", "Ireland"),
    ("nz", "New Zealand"),
    ("sg", "Singapore"),
    ("za", "South Africa"),
    ("gb", "United Kingdom"),
    ("us", "United States"),
)

STAAN = Service(
    id="staan",
    name="Staan",
    company="European Search Perspective",
    host="api.staan.ai",
    currency="EUR",
    # 2 credits for a search with page text, €0.002 a credit; 2,000 credits free a month.
    price=0.004,
    free=4.0,
    limits=(4.0, 10.0, 25.0, 50.0),
    languages=(
        *(Language(f"en-{c}", f"English ({country})") for c, country in _ENGLISH),
        Language("fr-fr", "French (France)"),
        Language("de-de", "German (Germany)"),
    ),
    default_language="en-gb",
    checked="2026-12-07",
)

BRAVE = Service(
    id="brave",
    name="Brave Search",
    company="Brave Software",
    host="api.search.brave.com",
    currency="USD",
    # $5 per 1,000 searches; $5 of credit free each month.
    price=0.005,
    free=5.0,
    limits=(5.0, 10.0, 25.0, 50.0),
    languages=tuple(
        Language(code, name)
        for code, name in (
            ("ar", "Arabic"),
            ("bg", "Bulgarian"),
            ("ca", "Catalan"),
            ("zh-hans", "Chinese (Simplified)"),
            ("zh-hant", "Chinese (Traditional)"),
            ("hr", "Croatian"),
            ("cs", "Czech"),
            ("da", "Danish"),
            ("nl", "Dutch"),
            ("en", "English"),
            ("en-gb", "English (United Kingdom)"),
            ("et", "Estonian"),
            ("fi", "Finnish"),
            ("fr", "French"),
            ("de", "German"),
            ("he", "Hebrew"),
            ("hi", "Hindi"),
            ("hu", "Hungarian"),
            ("is", "Icelandic"),
            ("it", "Italian"),
            ("jp", "Japanese"),
            ("ko", "Korean"),
            ("lv", "Latvian"),
            ("lt", "Lithuanian"),
            ("nb", "Norwegian"),
            ("pl", "Polish"),
            ("pt-br", "Portuguese (Brazil)"),
            ("pt-pt", "Portuguese (Portugal)"),
            ("ro", "Romanian"),
            ("ru", "Russian"),
            ("sr", "Serbian"),
            ("sk", "Slovak"),
            ("sl", "Slovenian"),
            ("es", "Spanish"),
            ("sv", "Swedish"),
            ("tr", "Turkish"),
            ("uk", "Ukrainian"),
            ("vi", "Vietnamese"),
        )
    ),
    default_language="en",
    checked="2026-12-08",
)

SERVICES: dict[str, Service] = {s.id: s for s in (STAAN, BRAVE)}


def language_name(service_id: str, code: str | None) -> str | None:
    service = SERVICES.get(service_id)
    if service is None or code is None:
        return None
    return next((lang.name for lang in service.languages if lang.code == code), None)


def valid_language(service_id: str, code: str) -> bool:
    return language_name(service_id, code) is not None


def cost(service_id: str, searches: int) -> float:
    """What ``searches`` cost at the service's list price, the free part included."""
    service = SERVICES.get(service_id)
    return round(searches * service.price, 6) if service else 0.0


def to_pay(service_id: str, searches: int) -> float:
    """What is left to pay after the free part: the cost above the monthly allowance."""
    service = SERVICES.get(service_id)
    return max(0.0, cost(service_id, searches) - service.free) if service else 0.0
