"""HTTP endpoints for settings, the network allowlist, the support bundle and build facts."""

from anyio import from_thread
from fastapi import APIRouter, Request, status

from aios_backend.apps.settings import service
from aios_backend.apps.settings.schemas import (
    AllowlistEntry,
    MaskingOut,
    MaskingPatch,
    MaskingTermIn,
    MaskingTermOut,
    NamesModelOut,
    SettingsOut,
    SettingsPatch,
    SupportBundleIn,
    SupportBundleOut,
    SystemInfo,
    UpdateCheckIn,
)
from aios_backend.deps import AppSettings, Engine
from db.session import DbSession

router = APIRouter(tags=["settings"])


@router.get("/settings", summary="User settings")
def get_settings(session: DbSession) -> SettingsOut:
    return service.get(session)


@router.patch("/settings", summary="Change some settings; omitted fields stay as they are")
def update_settings(body: SettingsPatch, session: DbSession, engine: Engine) -> SettingsOut:
    # Sync route (runs in a worker thread): the process manager lives on the event loop.
    return service.update(
        session,
        body.model_dump(exclude_unset=True),
        apply_safe_mode=lambda on: from_thread.run(engine.set_safe_mode, on),
    )


@router.post(
    "/settings/update-check",
    summary="Record the result of an update check (sent by Electron main's updater)",
)
def record_update_check(body: UpdateCheckIn, session: DbSession) -> SettingsOut:
    return service.record_update_check(session, body.update_available, manual=body.manual)


@router.get("/system/network", summary="Every host AIOS may connect to")
def network(session: DbSession, settings: AppSettings) -> list[AllowlistEntry]:
    return service.network(session, settings)


@router.post(
    "/system/support-bundle",
    status_code=status.HTTP_201_CREATED,
    summary="Zip the log folder (logs only, never databases or keys)",
)
def support_bundle(body: SupportBundleIn, settings: AppSettings) -> SupportBundleOut:
    return service.support_bundle(settings, body.path)


@router.get("/system/info", summary="Version, data folders and licences (About, Data)")
def system_info(settings: AppSettings) -> SystemInfo:
    return service.info(settings)


# ------------------------------------------------------------------ prompt masking
@router.get(
    "/settings/masking",
    summary="Which private details are hidden from linked third-party AI models",
)
def get_masking(session: DbSession, settings: AppSettings) -> MaskingOut:
    return service.masking(session, settings.prompt_masking)


@router.patch(
    "/settings/masking",
    summary="Switch categories on or off; passwords and secrets cannot be switched off",
)
def update_masking(body: MaskingPatch, session: DbSession, settings: AppSettings) -> MaskingOut:
    return service.update_masking(
        session, body.categories, body.health_check, settings.prompt_masking
    )


@router.get("/settings/names-model", summary="The names model of prompt masking")
def names_model(request: Request) -> NamesModelOut:
    return service.names_model(getattr(request.app.state, "names_model", None))


@router.post(
    "/settings/names-model/download",
    summary="Download the pinned names model (about 135 MB) through the network door",
)
def download_names_model(session: DbSession, request: Request) -> NamesModelOut:
    return service.download_names_model(session, getattr(request.app.state, "names_model", None))


@router.get(
    "/workspaces/{workspace_id}/masking-terms",
    summary="Words this workspace always hides, or never hides, from linked AI models",
)
def list_masking_terms(workspace_id: str, session: DbSession) -> list[MaskingTermOut]:
    return service.masking_terms(session, workspace_id)


@router.post(
    "/workspaces/{workspace_id}/masking-terms",
    status_code=status.HTTP_201_CREATED,
    summary="Add a word to the always-hide or never-hide list",
)
def add_masking_term(workspace_id: str, body: MaskingTermIn, session: DbSession) -> MaskingTermOut:
    return service.add_masking_term(session, workspace_id, body.term, body.kind)


@router.delete(
    "/workspaces/{workspace_id}/masking-terms/{term_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a word from the lists",
)
def delete_masking_term(workspace_id: str, term_id: str, session: DbSession) -> None:
    service.delete_masking_term(session, workspace_id, term_id)
