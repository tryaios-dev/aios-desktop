"""App factory for the local API, called only by Electron main with the launch token."""

import asyncio
import logging
import platform
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from aios_backend import connector_manager, linked, prices
from aios_backend.apps.attachments import service as attachments_service
from aios_backend.apps.attachments.router import router as attachments_router
from aios_backend.apps.chat.answers import AnswerSource
from aios_backend.apps.chat.router import router as chat_router
from aios_backend.apps.devices import repository as devices_repository
from aios_backend.apps.devices import service as devices_service
from aios_backend.apps.devices.pairing import PhoneRuntime
from aios_backend.apps.devices.router import connector_router
from aios_backend.apps.devices.router import router as devices_router
from aios_backend.apps.documents.router import router as documents_router
from aios_backend.apps.evidence.router import router as evidence_router
from aios_backend.apps.knowledge import service as knowledge_service
from aios_backend.apps.knowledge.finds import DetailsCheck
from aios_backend.apps.knowledge.queue import ReadingQueue
from aios_backend.apps.knowledge.router import router as knowledge_router
from aios_backend.apps.media.router import router as media_router
from aios_backend.apps.models import service as models_service
from aios_backend.apps.models.downloads import Downloads
from aios_backend.apps.models.engine import LocalEngine
from aios_backend.apps.models.mirror import ModelMirror
from aios_backend.apps.models.router import router as models_router
from aios_backend.apps.network_security import repository as network_repository
from aios_backend.apps.network_security import service as network_service
from aios_backend.apps.network_security.router import router as network_router
from aios_backend.apps.projects.router import router as projects_router
from aios_backend.apps.resources import service as resources_service
from aios_backend.apps.resources.router import router as resources_router
from aios_backend.apps.search.router import router as search_router
from aios_backend.apps.settings import service as settings_service
from aios_backend.apps.settings.router import router as settings_router
from aios_backend.apps.setup.router import router as setup_router
from aios_backend.apps.skills.router import router as skills_router
from aios_backend.apps.voice.router import router as voice_router
from aios_backend.apps.voice.service import Recordings as VoiceRecordings
from aios_backend.apps.voice.service import Sessions as VoiceSessions
from aios_backend.components import Components, ComponentState
from aios_backend.config import Profile, Settings
from aios_backend.device_api import router as device_api_router
from aios_backend.engine import EngineManager
from aios_backend.engine.launcher import DEFAULT_STEP
from aios_backend.errors import AppError
from aios_backend.evidence import process as writer_process
from aios_backend.evidence import pump
from aios_backend.evidence.client import WriterClient
from aios_backend.library import levels, meaning
from aios_backend.local import LocalModels
from aios_backend.media import MediaSource
from aios_backend.origin import HuggingFaceOrigin
from aios_backend.privacy import entities as privacy_entities
from aios_backend.privacy import privaite
from aios_backend.privacy import rules as privacy_rules
from aios_backend.routes import VERSION
from aios_backend.routes import router as system_router
from aios_backend.runtime import Generations
from aios_backend.voice import VoiceManager
from aios_common import platforms
from aios_common.asgi_auth import LoopbackTokenMiddleware
from aios_common.logging import file_handler, get_logger, log_event
from aios_common.platforms.network import NetworkReader
from aios_common.platforms.network_logs import NetworkLogs
from db.session import Database
from db.sqlcipher import DatabaseKeyMissing

log = get_logger("api")


def configure_logging(settings: Settings) -> None:
    """Content-free file log (aios_common.logging retention). Access lines are off (paths)."""
    handler: logging.Handler = logging.NullHandler()
    if settings.log_file is not None:
        # Content-free, rotating, and the folder kept within 14 days and 20 MB (M-21).
        handler = file_handler(settings.log_file, "backend")
    for name in ("aios", "uvicorn.error", "alembic"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.propagate = False
        logger.setLevel(logging.INFO if name == "aios" else logging.WARNING)
    logging.getLogger("uvicorn.access").disabled = True


def register_error_handlers(app: FastAPI) -> None:
    """Error bodies are a code only; never echo user input back."""

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    @app.exception_handler(HTTPException)
    async def _http(request: Request, exc: HTTPException) -> JSONResponse:
        code = exc.detail if isinstance(exc.detail, str) else "error"
        return JSONResponse({"error": code}, status_code=exc.status_code)

    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"error": exc.code}, status_code=exc.status)

    @app.exception_handler(DatabaseKeyMissing)
    async def _locked(request: Request, exc: DatabaseKeyMissing) -> JSONResponse:
        return JSONResponse({"error": "store_locked"}, status_code=503)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log_event(log, "unhandled_error", error_code=type(exc).__name__, status=500)
        return JSONResponse({"error": "internal_error"}, status_code=500)


def reread_hardware(
    database: Database, settings: Settings, engine: LocalEngine | None, devices: bool
) -> None:
    """This computer's hardware, read again at start-up; the last reading stays if it fails."""
    try:
        with database.session() as session:
            if models_service.reread_hardware(session, settings, engine, devices):
                session.commit()
    except Exception as exc:
        log_event(log, "hardware_unreadable", error_code=type(exc).__name__)


def choose_only_model(database: Database) -> None:
    """With no AI model chosen and exactly one installed, choose it (test findings, issue 11)."""
    try:
        with database.session() as session:
            if models_service.choose_only_model(session) is not None:
                session.commit()
                log_event(log, "default_model_chosen")
    except Exception as exc:  # chats.db locked or unreadable: nothing to choose from
        log_event(log, "default_model_unreadable", error_code=type(exc).__name__)


def remember_resource_models(database: Database) -> None:
    """The chat models each linked resource's key can use, as listed when it was linked."""
    try:
        with database.session() as session:
            resources_service.remember_models(session)
    except Exception as exc:  # chats.db locked or unreadable: the resources' own models apply
        log_event(log, "resource_models_unreadable", error_code=type(exc).__name__)


def index_knowledge(database: Database) -> None:
    """Passages for documents in My secure knowledge read before passages existed (migration
    0024). In the background at start-up; a library that cannot be read now is indexed next time."""
    try:
        with database.session() as session:
            if knowledge_service.index_missing(session):
                session.commit()
        # Read again once, a few at a time, documents read before headings, sheets and rows
        # were kept (B3, F5).
        while True:
            with database.session() as session:
                done = knowledge_service.read_again_old(session)
                session.commit()
            if not done:
                break
    except Exception as exc:
        log_event(log, "knowledge_index_failed", error_code=type(exc).__name__)


def load_safe_mode(database: Database) -> bool:
    """Saved Safe mode; off if chats.db cannot be read (then nothing else works either)."""
    try:
        with database.session() as session:
            return settings_service.safe_mode_cpu(session)
    except Exception as exc:
        log_event(log, "safe_mode_unreadable", error_code=type(exc).__name__)
        return False


def create_app(
    settings: Settings,
    db: Database | None = None,
    answers: AnswerSource | None = None,
    local_engine: LocalEngine | None = None,
    mirror: ModelMirror | None = None,
    writer: WriterClient | None = None,
    start_writer: bool = False,
    signing_seed: Callable[[], bytes] | None = None,
    local: bool = False,
    media: MediaSource | None = None,
    network_reader: Callable[[], NetworkReader] | None = None,
    network_logs: Callable[[], NetworkLogs] | None = None,
) -> FastAPI:
    """The seams below are None until their modules exist; the endpoints then answer 409/503.

    ``answers``: what produces chat answers. ``local_engine``: start / benchmark / status for the
    models app (apps/models/engine.py); the process manager itself is ``app.state.engine``.
    ``mirror``: the AIOS model mirror (downloads, catalogue check).
    ``writer``: the evidence writer's API (tests pass one); ``start_writer`` starts
    evidence-writer as a child process instead (backend.exe, ``aios-backend serve``).
    Without either, evidence stays queued in the outbox (pending) and export answers 503.
    ``media``: what makes pictures and videos (R-7): the provider router in front of the company
    server's media service (backend.exe), or a fake in tests. None: ``media_unavailable``.
    ``network_reader``: what the Network security skill reads (tests pass a fake); by default
    this computer, through the platform layer. ``network_logs``: the same for version 2
    (administrator mode and the logs Windows writes).
    ``local``: answer with the installed model through the engine and download models from
    their origin (backend.exe, ``aios-backend serve``); seams passed explicitly still win.
    """
    database = db or Database(settings)
    # Provider list prices (Option 1): a newer downloaded copy, if any, is kept in the data folder.
    prices.use_folder(settings.backups_dir.parent)
    # Prompt masking (linked third-party models): off only through operator.json.
    privacy_rules.ENABLED = settings.prompt_masking
    privacy_rules.ORG_LOCKED = frozenset(
        c for c in settings.masking_locked if c in privacy_rules.SWITCHABLE
    )
    privacy_rules.ORG_HIDE = settings.masking_hide
    privacy_rules.LINKED_DOCUMENTS = settings.linked_documents
    # Security levels (R14): the organisation's lowest level, from operator.json, and whether any
    # level lets documents go to a linked AI model.
    levels.LOWEST = settings.knowledge_lowest_level
    levels.DOOR = not privacy_rules.documents_locked()
    components = Components()
    local_models: LocalModels | None = None
    engine = EngineManager(
        settings.engine_root,
        settings.models_dir,
        settings.backups_dir.parent / "engine-tmp",  # data folder; models may sit elsewhere
        components,
        idle_unload_s=settings.engine_idle_unload_s,
        model_fn=(lambda: local_models.default_path() if local_models else None) if local else None,
        step_fn=(lambda path: local_models.step_size(path) if local_models else DEFAULT_STEP),
    )
    voice = VoiceManager(
        settings.voice_root,
        settings.models_dir,
        settings.backups_dir.parent / "voice-tmp",
        lambda: engine.job,
        prefer_gpu=lambda: engine.gpu_found and not engine.safe_mode,
    )
    if local:
        local_models = LocalModels(database, engine, components)
        answers = answers or local_models
        local_engine = local_engine or local_models
        mirror = mirror or HuggingFaceOrigin()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        manager: EngineManager = app.state.engine
        if local_models is not None:
            local_models.bind(asyncio.get_running_loop())
        await manager.set_safe_mode(load_safe_mode(database))  # before any engine can start
        await asyncio.to_thread(choose_only_model, database)
        await asyncio.to_thread(remember_resource_models, database)
        await manager.startup()  # ends orphaned engines (IPC-52), starts the watcher
        await voice.startup()  # the same for whisper-server (IPC-38)
        app.state.network.start()  # checks only while the Network security skill is on
        # Memory, processor, disk: milliseconds, read before the app asks, so it shows them.
        engine_api = app.state.local_engine
        await asyncio.to_thread(reread_hardware, database, settings, engine_api, False)
        # The engine's device list takes a few seconds: in the background, start-up does not wait.
        reading = asyncio.create_task(
            asyncio.to_thread(reread_hardware, database, settings, engine_api, True)
        )
        indexing = asyncio.create_task(asyncio.to_thread(index_knowledge, database))
        queue: ReadingQueue | None = app.state.knowledge_queue
        if queue is not None:
            queue.start()  # files left waiting when the app stopped are read now (B1)
            app.state.details_check.start()  # goes on where it stopped (Document masking B20)
            # Files of a conversation left Reading when the app stopped (Files in a
            # conversation B6).
            asyncio.create_task(asyncio.to_thread(attachments_service.read_waiting, database))
        if indexer is not None:
            # The model is opened in the background: start-up does not wait for it.
            opening = asyncio.create_task(
                asyncio.to_thread(lambda: meaning.use(meaning.load(settings.models_dir)))
            )
            indexer.start()
        child = None
        if app.state.writer is None and start_writer:
            try:
                # Started again if it exits while the backend runs (crash recovery).
                child = await asyncio.to_thread(
                    writer_process.SupervisedWriter,
                    lambda: writer_process.start(settings, manager.job),
                )
                app.state.writer = child
            except writer_process.WriterStartError:
                components.evidence_writer = ComponentState.FAILED
        pumping = None
        if app.state.writer is not None:
            components.evidence_writer = ComponentState.STARTING
            pumping = asyncio.create_task(pump.run(database, app.state.writer, components))
        yield
        await asyncio.wait([reading, indexing], timeout=10)  # work still running finishes first
        if queue is not None:
            await asyncio.to_thread(queue.stop)
            await asyncio.to_thread(app.state.details_check.stop)
        if indexer is not None:
            await asyncio.wait([opening], timeout=10)
            await asyncio.to_thread(indexer.stop)
            meaning.use(None)
        # A summary still being written after the last answer: let it finish briefly (G-05).
        await asyncio.to_thread(app.state.generations.background.wait, 5.0)
        if pumping is not None:
            pumping.cancel()
            try:
                await asyncio.to_thread(pump.shutdown_checkpoint, database, app.state.writer)
            except Exception as exc:  # the writer is gone: events stay queued for next time
                log_event(log, "shutdown_checkpoint_failed", error_code=type(exc).__name__)
        if child is not None:
            child.stop()
        if app.state.phone_manager is not None:  # phone access: the connector ends first
            await asyncio.to_thread(app.state.phone_manager.stop)
        await asyncio.to_thread(app.state.network.close)
        await app.state.voice_sessions.close()
        await app.state.voice_recordings.close()
        await voice.shutdown()
        await manager.shutdown()
        database.dispose()

    docs = settings.docs_enabled
    app = FastAPI(
        title="AIOS Local API",
        version=VERSION,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = database
    app.state.components = components
    app.state.engine = engine
    app.state.voice = voice
    app.state.voice_sessions = VoiceSessions(voice)
    app.state.voice_recordings = VoiceRecordings(voice)
    app.state.answers = answers
    app.state.resource_check = linked.check  # a key is checked before it is stored
    app.state.resource_models = linked.chat_models  # and every chat model it can use offered
    # Loads the names-and-companies model in the background, so the first masked message does
    # not wait for it: backend.exe after READY with a cloud model linked, and when one is linked.
    app.state.masking_warm = (
        privacy_entities.warm_soon if local and settings.prompt_masking else None
    )
    app.state.media = media
    app.state.generations = Generations()
    app.state.local_engine = local_engine
    app.state.mirror = mirror
    app.state.writer = writer
    # Where restore reads the writer's new signing key to wrap it again: the OS key store, or the
    # fixed development seed. Tests that rotate keys pass their own.
    app.state.signing_seed = signing_seed
    app.state.downloads = Downloads()
    # Files added to My secure knowledge are read one by one in the background (backend.exe);
    # without it (tests, development) they are read as they are added.
    app.state.knowledge_queue = ReadingQueue(database) if local else None
    app.state.details_check = DetailsCheck(database, app.state.generations) if local else None
    # The meaning index (whole-library spec B5): its pinned model, downloaded on request, and the
    # background indexer. Without the model, keyword search answers alone (C11).
    app.state.search_model = meaning.ModelFiles(settings.models_dir) if local else None
    # The names model of prompt masking, downloaded when the person asks (Settings, Privacy).
    privacy_entities.use_folder(settings.models_dir)
    app.state.names_model = (
        meaning.ModelFiles(
            settings.models_dir,
            model=privaite.MODEL,
            folder=privaite.FOLDER,
            files=privaite.FILES,
            ready=lambda: privacy_entities.use_folder(settings.models_dir),
        )
        if local
        else None
    )
    indexer = meaning.Indexer(database, app.state.generations) if local else None
    desktop = settings.profile == Profile.DESKTOP
    app.state.network = network_service.NetworkChecks(
        database,
        network_repository.Store(settings),
        network_reader
        or (lambda: platforms.current().network_reader(network_service.own_pids(desktop))),
        app.state.generations,
        lambda: app.state.answers,
        logs=network_logs or (lambda: platforms.current().network_logs()),
    )
    # Phones and tablets (ADR 0023): nothing runs until phone access is switched on.
    phone = PhoneRuntime(host_name=platform.node())
    app.state.phone = phone
    app.state.phone_firewall = platforms.current().link_firewall(
        connector_manager.installed_program()
    )
    app.state.phone_manager = None
    app.state.phone_switch = lambda enabled: None  # until the API serves (tests pass a fake)
    app.state.phone_restart = lambda: None  # remote access changed: the connector starts again

    def phone_remote() -> tuple[bool, list[str]]:
        """Read at every connector start (MOB-CONN-01): remote access and its relays, or
        (False, []) - then the connector names no relay (MOB-CONN-02)."""
        with database.session() as session:
            found = devices_service.remote_now(session, settings.phone_relay_urls)
            session.commit()
        return found

    def phone_start(port: int) -> None:
        """backend.exe, once the local API answers: the connector can now reach it."""
        manager = connector_manager.ConnectorManager(
            phone,
            lambda: connector_manager.start(settings, engine.job, port, phone_remote()),
        )
        app.state.phone_manager = manager
        app.state.phone_switch = manager.switch
        app.state.phone_restart = manager.restart
        try:
            with database.session() as session:
                enabled = devices_repository.access(session).enabled
                session.commit()
        except Exception as exc:  # chats.db locked: phone access stays off this time
            log_event(log, "phone_access_unreadable", error_code=type(exc).__name__)
            return
        if enabled:
            threading.Thread(target=manager.start, name="aios-connector-start", daemon=True).start()

    app.state.phone_start = phone_start
    register_error_handlers(app)
    app.include_router(system_router)
    for router in (
        setup_router,
        projects_router,
        chat_router,
        attachments_router,
        documents_router,
        search_router,
        evidence_router,
        settings_router,
        models_router,
        knowledge_router,
        media_router,
        skills_router,
        resources_router,
        voice_router,
        network_router,
        devices_router,
        connector_router,
        device_api_router,
    ):
        app.include_router(router)
    app.add_middleware(
        LoopbackTokenMiddleware,
        public_paths=settings.public_paths,
        # process-ipc v2, IPC-71: the connector's token here and nowhere else; never the launch
        # token here.
        scoped=((("/device/v1/", "/connector/v1/"), connector_manager.connector_token),),
    )
    return app
