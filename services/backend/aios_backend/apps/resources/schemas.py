"""Request and response bodies of the resources app."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class LinkIn(BaseModel):
    # Sent by Electron main, never by the window (invariant 3): main reads it from the clipboard.
    # None: nothing usable was on the clipboard (``resource_key_missing``).
    api_key: str | None = Field(default=None, min_length=16, max_length=512, repr=False)
    monthly_limit: float | None = Field(default=None, ge=0, le=100_000)
    # A web search service: the language and country it searches in (one of its ``languages``);
    # None: the service's default.
    language: str | None = Field(default=None, min_length=2, max_length=16)


class LanguageIn(BaseModel):
    """A web search service's new search language, used from the next search."""

    language: str = Field(min_length=2, max_length=16)


class SearchLanguageOut(BaseModel):
    code: str
    name: str


class SearchServiceOut(BaseModel):
    """A web search service a person can link, with its list price (AIOS adds nothing)."""

    id: str
    name: str
    company: str
    host: str
    currency: Literal["EUR", "USD"]
    price: float  # one search with page text
    free: float  # given free each month, in ``currency``
    limits: list[float]  # the monthly limits to choose from; the first is the free part
    languages: list[SearchLanguageOut]
    default_language: str
    checked: date


class ResourceModelOut(BaseModel):
    """One model of a linked resource: what the person can pick in a conversation, and what it
    used this calendar month (UTC) at the company's price for it."""

    id: str
    name: str
    tokens_in: int = 0
    tokens_out: int = 0
    uses: int = 0  # answers it has written
    # The price per million tokens it is charged at (its own, else its resource's); None: not set.
    price_in: float | None = None
    price_out: float | None = None
    spent: float = 0.0  # this month


class LinkedResourceOut(BaseModel):
    id: str
    name: str
    model_id: str
    linked_at: datetime
    monthly_limit: float | None
    spent: float  # this month: tokens x the company's price (0 while no price is set)
    uses: int  # answers the resource has written
    # This calendar month (UTC): tokens read and written, as the provider reported them.
    tokens_in: int = 0
    tokens_out: int = 0
    # The company's price per million tokens; None: not set.
    price_in: float | None = None
    price_out: float | None = None
    # "chat" (a cloud AI model to talk to), "video" (makes videos in Images & video) or "search"
    # (a web search service). For a video resource ``uses`` counts videos made, ``price_in`` is
    # the price per second of video. For a search service ``uses`` counts searches, ``spent`` is
    # this month's searches at list price, the free part included, in ``currency``.
    kind: Literal["chat", "video", "search"] = "chat"
    currency: Literal["EUR", "USD"] = "USD"
    searches: int = 0  # this month
    to_pay: float = 0.0  # this month, above the free part
    language: str | None = None  # the search language (its code)
    language_name: str | None = None
    videos: int = 0  # this month
    video_seconds: float = 0.0  # this month
    # A chat resource's models (the first is its default), each with its own usage and price.
    models: list[ResourceModelOut] = []


class LimitIn(BaseModel):
    """A new monthly spending limit in the resource's currency (US dollars, or euros for Staan);
    null: no limit (not offered for a web search service)."""

    monthly_limit: float | None = Field(default=None, ge=0, le=100_000)


class ModelPriceOut(BaseModel):
    id: str
    name: str
    price_in: float  # US dollars per million tokens read
    price_out: float  # US dollars per million tokens written


class ProviderPricesOut(BaseModel):
    """One provider's list prices, as the price list on this computer has them."""

    id: str  # the resource id (claude, chatgpt, ...)
    provider: str  # Anthropic, OpenAI, ...
    prices_url: str  # the provider's own price page ("See Anthropic's prices")
    keys_url: str  # where the person makes an API key
    keys_site: str  # that page's site, as the button names it
    headline: str | None  # the model shown on the list row
    note: str | None
    models: list[ModelPriceOut]


class PriceListOut(BaseModel):
    """The providers' list prices in US dollars (AIOS adds nothing), with the date they were
    checked. ``stale``: more than 30 days old and no newer list could be fetched."""

    checked: date
    stale: bool
    providers: list[ProviderPricesOut]
