"""HTTP endpoints for Add resources to my AI. Thin: validate, call the service."""

from fastapi import APIRouter, Response, status

from aios_backend.apps.resources import service
from aios_backend.apps.resources.deps import KeyCheck, MaskingWarm, Models
from aios_backend.apps.resources.schemas import LimitIn, LinkedResourceOut, LinkIn, PriceListOut
from db.session import DbSession

router = APIRouter(tags=["resources"])


@router.get("/resources/prices", summary="The providers' list prices in US dollars, dated")
def price_list(session: DbSession) -> PriceListOut:
    return service.price_list(session)


@router.post("/resources/prices/check", summary="Try to fetch a newer price list (Check again)")
def check_prices(session: DbSession) -> PriceListOut:
    return service.price_list(session, check=True)


@router.get("/resources", summary="The cloud AI models linked to this AIOS")
def list_linked(session: DbSession) -> list[LinkedResourceOut]:
    return service.list_linked(session)


@router.post("/resources/{resource_id}/link", summary="Check the API key, store it, link")
def link(
    resource_id: str,
    body: LinkIn,
    session: DbSession,
    check: KeyCheck,
    models: Models,
    warm: MaskingWarm,
) -> LinkedResourceOut:
    linked = service.link(session, resource_id, body.api_key, body.monthly_limit, check, models)
    warm()  # what goes to it is masked: the names model loads now, not with the first message
    return linked


@router.delete(
    "/resources/{resource_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unlink: remove the key; nothing is sent",
)
def unlink(resource_id: str, session: DbSession) -> Response:
    service.unlink(session, resource_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/resources/{resource_id}", summary="Change the monthly spending limit")
def set_limit(resource_id: str, body: LimitIn, session: DbSession) -> LinkedResourceOut:
    return service.set_limit(session, resource_id, body.monthly_limit)
