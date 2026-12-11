"""Link and unlink cloud AI models and web search services (Resources page).

Linking checks the API key with the resource (``GET /models``; a web search service: one search
for one result) and stores it only in the OS key store; nothing from a conversation is sent.
Unlinking removes the key; conversations that were on the resource answer ``resource_not_linked``
until the person moves them (moving back to Local never asks).

AIOS uses one web search service at a time: linking the second unlinks the first, once the new
key is checked (F2, B4).
"""

import json
import uuid
from collections.abc import Callable
from datetime import date

from sqlalchemy.orm import Session

from aios_backend import linked_config as config
from aios_backend import prices
from aios_backend.apps.resources import repository as repo
from aios_backend.apps.resources.schemas import (
    LinkedResourceOut,
    ModelPriceOut,
    PriceListOut,
    ProviderPricesOut,
    ResourceModelOut,
    SearchLanguageOut,
    SearchServiceOut,
)
from aios_backend.errors import AppError, not_found
from aios_backend.websearch import services as search_services
from aios_common.logging import get_logger, log_event
from db.base import utcnow
from db.models import LinkedResource, WebSearch

log = get_logger("resources")

#: Checks a key with the resource before it is stored (``aios_backend.linked.check``).
Check = Callable[[str, str], str | None]
#: The chat models a key can use (``aios_backend.linked.chat_models``): a list or an error code.
ModelList = Callable[[str, str], list[str] | str]


def _remember(row: LinkedResource) -> None:
    """Offer the models the resource's key could use when it was linked."""
    try:
        found = json.loads(row.models) if row.models else None
    except ValueError:
        found = None
    ok = isinstance(found, list) and all(isinstance(m, str) for m in found)
    config.set_listed(row.id, found if ok else None)


def remember_models(session: Session) -> None:
    """At start-up: the model lists of every linked resource, for chat and the gateway."""
    for row in repo.all_linked(session):
        _remember(row)


def _search_out(session: Session, row: LinkedResource) -> LinkedResourceOut:
    service = search_services.SERVICES[row.id]
    searches = repo.searches(session, row.id, config.month_start(utcnow()))
    language = row.language or service.default_language
    return LinkedResourceOut(
        id=row.id,
        name=service.name,
        model_id=row.id,
        kind="search",
        linked_at=row.created_at,
        monthly_limit=row.monthly_limit,
        spent=search_services.cost(row.id, searches),
        uses=repo.searches(session, row.id),
        currency=service.currency,
        searches=searches,
        to_pay=search_services.to_pay(row.id, searches),
        language=language,
        language_name=search_services.language_name(row.id, language),
    )


def _out(session: Session, row: LinkedResource) -> LinkedResourceOut:
    if row.id in search_services.SERVICES:
        return _search_out(session, row)
    if row.id in config.MEDIA:
        made = repo.videos_made(session, row.id, config.month_start(utcnow()))
        seconds = made * config.VIDEO_SECONDS.get(row.id, 0.0)
        return LinkedResourceOut(
            id=row.id,
            name=config.NAMES.get(row.id, row.id),
            model_id=row.id,
            kind="video",
            linked_at=row.created_at,
            monthly_limit=row.monthly_limit,
            spent=config.media_cost(seconds, row.price_in),
            uses=repo.videos_made(session, row.id),
            videos=made,
            video_seconds=round(seconds, 1),
            price_in=row.price_in,
        )
    since = config.month_start(utcnow())
    ids = config.model_ids(row.id)
    # The provider's list price for each model (Option 1); an operator's own price wins.
    own_prices = repo.model_prices(session, ids)
    list_prices = prices.model_prices(row.id, ids, own_prices)
    fallback = (row.price_in, row.price_out)
    models = []
    for mid in config.model_ids(row.id):
        m = config.Model(mid, config.model_name(row.id, mid))
        tokens_in, tokens_out, _ = repo.usage(session, m.id, since)
        price_in, price_out = list_prices.get(m.id, (None, None))
        own = price_in is not None or price_out is not None
        models.append(
            ResourceModelOut(
                id=m.id,
                name=m.name,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                uses=repo.usage(session, m.id)[2],
                price_in=price_in if own else row.price_in,
                price_out=price_out if own else row.price_out,
                spent=config.cost(
                    tokens_in, tokens_out, *((price_in, price_out) if own else fallback)
                ),
            )
        )
    return LinkedResourceOut(
        id=row.id,
        name=config.NAMES.get(row.id, row.id),
        model_id=models[0].id,
        linked_at=row.created_at,
        monthly_limit=row.monthly_limit,
        spent=sum(m.spent for m in models),
        uses=sum(m.uses for m in models),
        tokens_in=sum(m.tokens_in for m in models),
        tokens_out=sum(m.tokens_out for m in models),
        price_in=row.price_in,
        price_out=row.price_out,
        models=models,
    )


def set_price(
    session: Session,
    resource_id: str,
    per_million_in: float | None,
    per_million_out: float | None,
    model_id: str | None = None,
) -> None:
    """The company's price per million tokens for a linked resource, or for one of its models
    (``model_id``: Claude Opus and Claude Haiku cost differently), or for a video resource its
    price per second of video in ``per_million_in`` (operator: ``aios-backend resource price``).
    None clears it: a model is then charged at its resource's price, a resource counts only
    tokens (or seconds)."""
    row = repo.get(session, resource_id)
    if row is None:
        raise not_found("resource")
    if any(p is not None and not 0 <= p <= 10_000 for p in (per_million_in, per_million_out)):
        raise AppError("resource_price_invalid", 400)
    if model_id is not None:
        if model_id not in config.model_ids(resource_id):
            raise AppError("resource_model_unknown", 400)
        repo.set_model_price(session, resource_id, model_id, per_million_in, per_million_out)
        log_event(log, "resource_price_set")
        return
    row.price_in, row.price_out = per_million_in, per_million_out
    session.flush()
    log_event(log, "resource_price_set")


def list_linked(session: Session) -> list[LinkedResourceOut]:
    """Linked resources whose key is still in the key store."""
    rows = [r for r in repo.all_linked(session) if config.stored_key(r.id)]
    for row in rows:
        _remember(row)
    return [_out(session, r) for r in rows]


def link(
    session: Session,
    resource_id: str,
    api_key: str | None,
    monthly_limit: float | None,
    check: Check,
    models: ModelList | None = None,
    language: str | None = None,
) -> LinkedResourceOut:
    """Link with the key the person copied (Option 1: their own account; AIOS provides no key).

    A web search service also takes its search language, and always has a monthly limit (the
    free part when none is given). Its key check is one search, counted towards the month."""
    if not config.linkable(resource_id):
        raise not_found("resource")
    search = search_services.SERVICES.get(resource_id)
    if search is not None:
        if language is not None and not search_services.valid_language(resource_id, language):
            raise AppError("search_language_invalid", 400)
        if monthly_limit is None:
            monthly_limit = search.free
    key = (api_key or "").strip()
    if not key:
        raise AppError("resource_key_missing", 400)
    if not config.valid_key(key):
        raise AppError("resource_key_invalid", 400)
    problem = check(resource_id, key)
    if problem is not None:
        log_event(log, "resource_link_refused", error_code=problem)
        raise AppError(problem, 400 if problem == "resource_key_rejected" else 502)
    # Every chat model this key can use is offered (checked again at each link).
    found = models(resource_id, key) if models is not None and resource_id in config.SPECS else None
    if search is not None:  # one service at a time: the other goes once this key is checked
        for other in search_services.SERVICES:
            if other != resource_id and config.stored_key(other):
                unlink(session, other)
    config.store_key(resource_id, key)
    row = repo.get(session, resource_id)
    if row is None:
        row = LinkedResource(id=resource_id)
        repo.add(session, row)
    row.monthly_limit = monthly_limit
    if search is not None:
        row.language = language or search.default_language
        # The check was a search: it counts towards the month like any other (no words kept).
        repo.add_search(session, WebSearch(id=str(uuid.uuid4()), service=resource_id, words=""))
    if isinstance(found, list) and found:
        row.models = json.dumps(found)
    _remember(row)
    session.flush()
    log_event(log, "resource_linked")
    return _out(session, row)


def unlink(session: Session, resource_id: str) -> None:
    if not config.linkable(resource_id):
        raise not_found("resource")
    config.remove_key(resource_id)
    row = repo.get(session, resource_id)
    if row is not None:
        repo.delete(session, row)
    log_event(log, "resource_unlinked")


def set_limit(session: Session, resource_id: str, monthly_limit: float | None) -> LinkedResourceOut:
    """Change a linked resource's monthly spending limit (its currency; None: no limit, which a
    web search service does not offer: Staan has no cap of its own, so this is the only one)."""
    row = repo.get(session, resource_id)
    if row is None or not config.stored_key(resource_id):
        raise not_found("resource")
    if monthly_limit is None and resource_id in search_services.SERVICES:
        raise AppError("search_limit_required", 400)
    row.monthly_limit = monthly_limit
    session.flush()
    log_event(log, "resource_limit_changed")
    return _out(session, row)


def set_language(session: Session, resource_id: str, language: str) -> LinkedResourceOut:
    """Change a linked web search service's search language, from its next search. Sends
    nothing."""
    row = repo.get(session, resource_id)
    if row is None or resource_id not in search_services.SERVICES:
        raise not_found("resource")
    if not config.stored_key(resource_id):
        raise not_found("resource")
    if not search_services.valid_language(resource_id, language):
        raise AppError("search_language_invalid", 400)
    row.language = language
    session.flush()
    log_event(log, "search_language_changed")
    return _out(session, row)


def search_services_out() -> list[SearchServiceOut]:
    """The web search services a person can link, with their list prices and languages."""
    return [
        SearchServiceOut(
            id=s.id,
            name=s.name,
            company=s.company,
            host=s.host,
            currency=s.currency,
            price=s.price,
            free=s.free,
            limits=list(s.limits),
            languages=[SearchLanguageOut(code=lang.code, name=lang.name) for lang in s.languages],
            default_language=s.default_language,
            checked=date.fromisoformat(s.checked),
        )
        for s in search_services.SERVICES.values()
    ]


def price_list(session: Session, check: bool = False) -> PriceListOut:
    """The providers' list prices on this computer. ``check``: first try to fetch a newer list
    (Check again). Otherwise a stale list is checked once a day while checks for updates are on."""
    if check:
        prices.check_again()
    else:
        prices.check_if_stale(repo.setting_flag(session, "update_check"))
    found = prices.current()
    return PriceListOut(
        checked=found.checked,
        stale=found.stale(),
        providers=[
            ProviderPricesOut(
                id=p.id,
                provider=p.provider,
                prices_url=p.prices_url,
                keys_url=p.keys_url,
                keys_site=p.keys_site,
                headline=p.headline,
                note=p.note,
                models=[
                    ModelPriceOut(id=m.id, name=m.name, price_in=m.price_in, price_out=m.price_out)
                    for m in p.models
                ],
            )
            for p in found.providers.values()
        ],
    )
