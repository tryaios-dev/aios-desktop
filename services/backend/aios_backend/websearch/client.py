"""Searching the web with the person's own key: Staan or Brave Search (R3, R4, R10).

One call per search, straight from this computer to the service; AIOS runs no search server and
holds no key of its own. What goes out is exactly the words the person checked, the search language
and the page text settings, with the key (R3). Nothing from the conversation goes with them.

* Staan: ``POST https://api.staan.ai/v2/search/web`` with the key as a bearer token; ``q``,
  ``market``, ``extra_snippets`` and ``max_snippets``.
* Brave Search: ``GET https://api.search.brave.com/res/v1/web/search`` with the key in
  ``X-Subscription-Token``; ``q``, ``search_lang`` and ``extra_snippets``.

Both answer ``web.results``, ten pages each with a title, an address, a snippet and the passages
of the page that fit the question (``extra_snippets``). AIOS opens none of these pages (R4): the
text the service sent back is all the AI reads, as plain untrusted text (R5).

The only host each client may reach is its service's (network door, M-22). The key is read from
the key store by the caller and never logged; only an event name and an error code are.

Security-relevant path: every change here needs the technical reviewer (.github/CODEOWNERS, B-01).
"""

from dataclasses import dataclass
from typing import Any

from aios_backend import net
from aios_backend.websearch.services import BRAVE, SERVICES, STAAN, Service
from aios_common.logging import get_logger, log_event

TIMEOUT_S = 10.0  # as Staan advises
CONNECT_S = 5.0
MAX_RESULTS = 10
MAX_SNIPPETS = 3
# What the key check searches for: one result for a word that says nothing about the person.
CHECK_WORDS = "weather"

log = get_logger("websearch")


@dataclass(frozen=True)
class Page:
    title: str
    url: str
    text: str  # the snippet and the passages that fit, as the service sent them


class SearchError(Exception):
    """A search that did not run: ``search_key_rejected`` (the key was refused),
    ``search_refused`` (the key was accepted but the search turned down, for example with no
    credit left), ``search_timeout`` (no answer in time) or ``search_unreachable`` (offline, or the
    service could not be reached)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _request(service: Service, key: str, words: str, language: str, count: int) -> dict[str, Any]:
    if service is STAAN:
        return {
            "method": "POST",
            "url": f"https://{service.host}/v2/search/web",
            "headers": {"Authorization": f"Bearer {key}", "Accept": "application/json"},
            "json": {
                "q": words,
                "market": language,
                "count": count,
                "extra_snippets": True,
                "max_snippets": MAX_SNIPPETS,
            },
        }
    return {
        "method": "GET",
        "url": f"https://{service.host}/res/v1/web/search",
        "headers": {"X-Subscription-Token": key, "Accept": "application/json"},
        "params": {
            "q": words,
            "search_lang": language,
            "count": count,
            "extra_snippets": "true",
        },
    }


def _pages(body: Any) -> list[Page]:
    web = body.get("web") if isinstance(body, dict) else None
    results = web.get("results") if isinstance(web, dict) else None
    if not isinstance(results, list):
        raise SearchError("search_refused")
    pages = []
    for r in results[:MAX_RESULTS]:
        if not isinstance(r, dict) or not isinstance(r.get("url"), str):
            continue
        snippet = r.get("snippet") or r.get("description") or ""
        extra = [s for s in r.get("extra_snippets") or [] if isinstance(s, str)]
        text = "\n".join(str(p) for p in (snippet, *extra) if p)
        pages.append(Page(str(r.get("title") or r["url"]), r["url"], text))
    return pages


def search(
    service_id: str, key: str, words: str, language: str, count: int = MAX_RESULTS, **client: Any
) -> list[Page]:
    """Search for ``words`` with ``service_id``; the pages found, or ``SearchError``."""
    service = SERVICES[service_id]
    try:
        with net.outbound_client(
            net.Allowlist(company=lambda: f"https://{service.host}"),
            timeout=net.Timeout(TIMEOUT_S, connect=CONNECT_S),
            **{k: v for k, v in client.items() if v is not None},
        ) as http:
            resp = http.request(**_request(service, key, words, language, count))
    except net.TimeoutException:
        log_event(log, "search_failed", error_code="search_timeout")
        raise SearchError("search_timeout") from None
    except (net.HostNotAllowed, net.HTTPError):
        log_event(log, "search_failed", error_code="search_unreachable")
        raise SearchError("search_unreachable") from None
    if resp.status_code in (401, 403):
        code = "search_key_rejected"
    elif resp.status_code != 200:
        code = "search_refused"
    else:
        try:
            return _pages(resp.json())
        except ValueError:
            code = "search_refused"
        except SearchError as exc:
            code = exc.code
    log_event(log, "search_failed", error_code=code)
    raise SearchError(code)


def check(service_id: str, key: str, **client: Any) -> str | None:
    """Ask the service whether ``key`` works, before it is stored: None if it does, else
    ``resource_key_rejected`` or ``resource_unreachable`` (the codes linking a model uses).

    Neither service documents a way to check a key without searching, so this makes one search
    for one result (``CHECK_WORDS``), which counts as one search towards the month."""
    service = SERVICES[service_id]
    try:
        search(service_id, key, CHECK_WORDS, service.default_language, count=1, **client)
    except SearchError as exc:
        return (
            "resource_key_rejected" if exc.code == "search_key_rejected" else "resource_unreachable"
        )
    return None


__all__ = ["BRAVE", "STAAN", "Page", "SearchError", "check", "search"]
