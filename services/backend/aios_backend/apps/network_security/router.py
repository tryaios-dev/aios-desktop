"""HTTP endpoints for Network security. Thin: validate, call the service."""

from fastapi import APIRouter, Request, Response, status

from aios_backend.apps.network_security import service
from aios_backend.apps.network_security.schemas import (
    AdminIn,
    CheckIn,
    HistoryOut,
    NetworkStateOut,
)
from db.session import DbSession

router = APIRouter(tags=["network-security"])


def _checks(request: Request) -> service.NetworkChecks:
    checks: service.NetworkChecks = request.app.state.network
    return checks


@router.get("/network-security", summary="The last check, the findings kept, a check under way")
def get_state(request: Request) -> NetworkStateOut:
    return _checks(request).state()


@router.post("/network-security/check", summary="Check now, or check one finding again")
def check(body: CheckIn, request: Request) -> NetworkStateOut:
    return _checks(request).check(body.finding_id)


@router.post(
    "/network-security/seen",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="The screen was opened: what is new is no longer marked in the menu",
)
def seen(request: Request) -> Response:
    _checks(request).mark_seen()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/network-security/findings/{finding_id}/explain",
    summary="Explain a finding with the AI model on this computer; not a conversation",
)
def explain(finding_id: str, request: Request) -> NetworkStateOut:
    return _checks(request).explain(finding_id)


@router.delete(
    "/network-security/findings",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete every finding and explanation kept; the next check starts from nothing",
)
def delete_findings(request: Request, session: DbSession) -> Response:
    _checks(request).delete()
    service.record_deleted(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/network-security/admin",
    summary="Switch administrator mode on or off: Windows asks for the approval (version 2)",
)
def switch_admin(body: AdminIn, request: Request) -> NetworkStateOut:
    return _checks(request).switch_admin(body.on)


@router.get(
    "/network-security/history",
    summary="Where each program connected over the last 14 days (version 2)",
)
def history(request: Request) -> HistoryOut:
    return _checks(request).history()
