"""Web search with the person's own key: Staan or Brave Search (designs "AIOS Web Search").

Linking a search service (F2, B4, B5, B6, R7), the one setting for the whole app (R1), and each
service's request: only the checked words, the search language and the page text settings go out,
with the key, to the service's one address (R3, R4, T2, T10).
"""

import json
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from aios_backend import linked_config, net
from aios_backend.websearch import client as websearch
from aios_backend.websearch import services

KEY = "staan-" + "k" * 30


@pytest.fixture
def keystore(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    store: dict[str, str] = {}
    monkeypatch.setattr(linked_config, "get_secret", store.get)
    monkeypatch.setattr(linked_config, "set_secret", store.__setitem__)
    monkeypatch.setattr(linked_config, "delete_secret", store.pop)
    return store


class SearchService:
    """api.staan.ai and api.search.brave.com as an httpx transport."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        result = {
            "title": "UK bank holidays",
            "url": "https://www.gov.uk/bank-holidays",
            "extra_snippets": ["Christmas Day: 25 December", 7],
        }
        if request.url.host == "api.staan.ai":
            result["snippet"] = "The next bank holiday in England and Wales is"
        else:
            result["description"] = "The next bank holiday in England and Wales is"
        return httpx.Response(200, json={"web": {"results": [result, {"title": "no address"}]}})


def _search(service: str, server: SearchService, words: str = "UK bank holidays 2027") -> list:
    return websearch.search(
        service, KEY, words, "en-gb", transport=httpx.MockTransport(server.handler)
    )


def test_t2_staan_gets_only_the_words_the_language_and_the_page_text_settings() -> None:
    server = SearchService()
    pages = _search("staan", server)
    sent = server.requests[-1]
    assert sent.method == "POST" and str(sent.url) == "https://api.staan.ai/v2/search/web"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(sent.content) == {
        "q": "UK bank holidays 2027",
        "market": "en-gb",
        "count": 10,
        "extra_snippets": True,
        "max_snippets": 3,
    }
    assert pages == [
        websearch.Page(
            "UK bank holidays",
            "https://www.gov.uk/bank-holidays",
            "The next bank holiday in England and Wales is\nChristmas Day: 25 December",
        )
    ]


def test_t2_brave_gets_only_the_words_the_language_and_the_page_text_settings() -> None:
    server = SearchService()
    pages = _search("brave", server, "restaurante italiene București")
    sent = server.requests[-1]
    assert sent.method == "GET" and sent.url.host == "api.search.brave.com"
    assert sent.url.path == "/res/v1/web/search" and not sent.content
    assert sent.headers["x-subscription-token"] == KEY and "authorization" not in sent.headers
    assert dict(sent.url.params) == {
        "q": "restaurante italiene București",
        "search_lang": "en-gb",
        "count": "10",
        "extra_snippets": "true",
    }
    assert [p.url for p in pages] == ["https://www.gov.uk/bank-holidays"]


def test_t10_a_search_service_reaches_only_its_own_address() -> None:
    # A redirect to anywhere else is refused before it is sent (network door, every hop).
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.staan.ai":
            return httpx.Response(302, headers={"location": "https://elsewhere.example/x"})
        raise AssertionError("left the allowlist")

    with pytest.raises(websearch.SearchError) as err:
        websearch.search("staan", KEY, "words", "en-gb", transport=httpx.MockTransport(handler))
    assert err.value.code == "search_unreachable"


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "search_key_rejected"), (403, "search_key_rejected"), (402, "search_refused")],
)
def test_t8_a_refused_search_says_why(status: int, code: str) -> None:
    with pytest.raises(websearch.SearchError) as err:
        _search("staan", SearchService(status))
    assert err.value.code == code


def test_t8_no_internet_and_no_answer_in_time_are_told_apart() -> None:
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    for handler, code in ((offline, "search_unreachable"), (slow, "search_timeout")):
        with pytest.raises(websearch.SearchError) as err:
            websearch.search("brave", KEY, "w", "en", transport=httpx.MockTransport(handler))
        assert err.value.code == code


def test_the_key_check_is_one_search_for_one_result() -> None:
    server = SearchService()
    assert websearch.check("staan", KEY, transport=httpx.MockTransport(server.handler)) is None
    body = json.loads(server.requests[-1].content)
    assert body["q"] == websearch.CHECK_WORDS and body["count"] == 1
    refused = SearchService(401)
    found = websearch.check("brave", KEY, transport=httpx.MockTransport(refused.handler))
    assert found == "resource_key_rejected"
    gone = SearchService(500)
    found = websearch.check("brave", KEY, transport=httpx.MockTransport(gone.handler))
    assert found == "resource_unreachable"


def test_both_services_are_on_the_allowlist_as_search_rows() -> None:
    rows = {a[0]: a for a in net.ALLOWLIST if a[4] == "search"}
    assert {k: v[1] for k, v in rows.items()} == {
        "linked-staan": "api.staan.ai",
        "linked-brave": "api.search.brave.com",
    }
    assert all(host not in {h for h, _ in net.FIXED} for _, host, *_ in rows.values())


def test_limits_start_with_the_free_part_and_cost_counts_it() -> None:
    assert services.STAAN.limits[0] == services.STAAN.free == 4.0
    assert services.BRAVE.limits[0] == services.BRAVE.free == 5.0
    # 1,240 Staan searches: 2,480 credits, €4.96, of which €4.00 is free.
    assert services.cost("staan", 1240) == pytest.approx(4.96)
    assert services.to_pay("staan", 1240) == pytest.approx(0.96)
    assert services.to_pay("brave", 900) == 0.0


# ------------------------------------------------------------------ linking (Resources page)
@pytest.fixture
def resources(client: TestClient, keystore: dict[str, str]) -> Iterator[TestClient]:
    client.app.state.resource_check = lambda rid, key: None  # type: ignore[attr-defined]
    client.app.state.resource_models = None  # type: ignore[attr-defined]
    client.app.state.masking_warm = lambda: None  # type: ignore[attr-defined]
    yield client


def _link(api: TestClient, rid: str, **body: object) -> httpx.Response:
    return api.post(f"/resources/{rid}/link", json={"api_key": KEY, **body})


def test_f2_linking_staan_keeps_its_key_language_and_a_limit(
    resources: TestClient, keystore: dict[str, str]
) -> None:
    out = _link(resources, "staan", language="de-de").json()
    assert out["kind"] == "search" and out["currency"] == "EUR"
    assert out["language"] == "de-de" and out["language_name"] == "German (Germany)"
    assert out["monthly_limit"] == 4.0  # none chosen: the free part, so it costs nothing
    assert out["searches"] == 1 and out["to_pay"] == 0.0  # the key check was one search
    assert keystore == {linked_config.key_name("staan"): KEY}
    assert resources.get("/resources").json()[0]["id"] == "staan"


def test_f2_a_language_the_service_does_not_have_is_refused(resources: TestClient) -> None:
    assert _link(resources, "staan", language="ro").json()["error"] == "search_language_invalid"
    _link(resources, "brave", language="ro")
    changed = resources.patch("/resources/brave/language", json={"language": "fr"}).json()
    assert changed["language"] == "fr" and changed["language_name"] == "French"
    bad = resources.patch("/resources/brave/language", json={"language": "en-us"})
    assert bad.json()["error"] == "search_language_invalid"


def test_b4_one_search_service_at_a_time_and_the_old_key_goes_only_after_the_new_is_checked(
    resources: TestClient, keystore: dict[str, str]
) -> None:
    _link(resources, "staan")
    resources.app.state.resource_check = lambda rid, key: "resource_key_rejected"  # type: ignore[attr-defined]
    assert _link(resources, "brave").json()["error"] == "resource_key_rejected"
    assert [r["id"] for r in resources.get("/resources").json()] == ["staan"]  # nothing changed
    resources.app.state.resource_check = lambda rid, key: None  # type: ignore[attr-defined]
    assert _link(resources, "brave").json()["currency"] == "USD"
    assert [r["id"] for r in resources.get("/resources").json()] == ["brave"]
    assert list(keystore) == [linked_config.key_name("brave")]
    assert linked_config.search_id() == "brave"
    assert not linked_config.any_linked()  # a search service is not a model to mask for


def test_r7_a_search_service_always_has_a_limit(resources: TestClient) -> None:
    _link(resources, "staan", monthly_limit=25)
    assert (
        resources.patch("/resources/staan", json={"monthly_limit": 10}).json()["monthly_limit"]
        == 10
    )
    refused = resources.patch("/resources/staan", json={"monthly_limit": None})
    assert refused.json()["error"] == "search_limit_required"


def test_the_services_are_listed_with_their_prices_and_languages(client: TestClient) -> None:
    listed = {s["id"]: s for s in client.get("/resources/search-services").json()}
    assert listed["staan"]["currency"] == "EUR" and listed["staan"]["limits"] == [4, 10, 25, 50]
    assert "ro" not in {lang["code"] for lang in listed["staan"]["languages"]}
    assert "ro" in {lang["code"] for lang in listed["brave"]["languages"]}


def test_r1_b6_web_search_turned_off_closes_the_linked_service(
    resources: TestClient,
) -> None:
    def search_rows() -> dict[str, bool]:
        flows = resources.get("/system/network").json()
        return {f["id"]: f["enabled"] for f in flows if f["kind"] == "search"}

    assert resources.get("/settings").json()["allow_web_search"] is True
    assert search_rows() == {"linked-staan": False, "linked-brave": False}
    _link(resources, "staan")
    assert search_rows() == {"linked-staan": True, "linked-brave": False}
    assert (
        resources.patch("/settings", json={"allow_web_search": False}).json()["allow_web_search"]
        is False
    )
    assert search_rows() == {"linked-staan": False, "linked-brave": False}
    assert resources.get("/resources").json()[0]["id"] == "staan"  # nothing is unlinked
