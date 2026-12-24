"""HTTP endpoints for conversations and messages (MVP 9.3). Thin: validate, call the service."""

from fastapi import APIRouter, Response, status
from fastapi.responses import StreamingResponse

from aios_backend.apps.chat import drafting, masking, service
from aios_backend.apps.chat.answers import Answers
from aios_backend.apps.chat.schemas import (
    AddAnswerIn,
    CheckIn,
    CheckOut,
    ContinueIn,
    ContinueOut,
    ConversationCreate,
    ConversationOut,
    ConversationPatch,
    DocumentChangeIn,
    DocumentEstimateIn,
    DocumentEstimateOut,
    DocumentIntentIn,
    DocumentIntentOut,
    DocumentPlanIn,
    DocumentPlanOut,
    DocumentPlanUpdateIn,
    DocumentWriteIn,
    Exchange,
    GenerationOut,
    MaskChoiceIn,
    MaskCopyIn,
    MaskPreviewIn,
    MaskPreviewOut,
    MaskRecordOut,
    MessageOut,
    ProviderChange,
    ProvidersStatus,
    RegenerateIn,
    RunIn,
    RunOut,
    SendIn,
    SuggestIn,
    SuggestOut,
    SummaryOut,
)
from aios_backend.apps.chat.searching import SearchClient
from aios_backend.deps import AppSettings
from aios_backend.runtime import GenerationsDep
from db.session import Db, DbSession

router = APIRouter(tags=["chat"])

# Server-Sent Events; Electron main reads them and forwards each one to the window over IPC.
STREAM_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {
        "content": {"text/event-stream": {}},
        "description": "Events: started, phase, delta, done, error (see docs/local-api-plan.md)",
    }
}
SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


@router.get(
    "/projects/{project_id}/conversations", summary="Conversations of a project, newest first"
)
def list_conversations(project_id: str, session: DbSession) -> list[ConversationOut]:
    return service.list_conversations(session, project_id)


@router.post(
    "/projects/{project_id}/conversations",
    status_code=status.HTTP_201_CREATED,
    summary="Start a conversation",
)
def create_conversation(
    project_id: str, body: ConversationCreate, session: DbSession, settings: AppSettings
) -> ConversationOut:
    return service.create_conversation(session, settings, project_id, body.title)


@router.get("/conversations/{conversation_id}", summary="One conversation")
def get_conversation(conversation_id: str, session: DbSession) -> ConversationOut:
    return service.get_conversation(session, conversation_id)


@router.patch(
    "/conversations/{conversation_id}",
    summary="Rename, archive, change model or switch Search the web",
)
def update_conversation(
    conversation_id: str, body: ConversationPatch, session: DbSession
) -> ConversationOut:
    return service.update_conversation(
        session, conversation_id, body.title, body.archived, body.model_id, body.web_search
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a conversation and its messages",
)
def delete_conversation(conversation_id: str, session: DbSession) -> None:
    service.delete_conversation(session, conversation_id)


@router.post(
    "/conversations/{conversation_id}/provider",
    summary="Move between Local, Company and a linked resource (leaving Local needs confirmation)",
)
def change_provider(
    conversation_id: str, body: ProviderChange, session: DbSession, settings: AppSettings
) -> ConversationOut:
    return service.change_provider(
        session,
        settings,
        conversation_id,
        body.to,
        body.confirmed,
        body.resource_id,
        body.model_id,
    )


@router.get("/conversations/{conversation_id}/messages", summary="Messages in order")
def list_messages(conversation_id: str, session: DbSession) -> list[MessageOut]:
    return service.list_messages(session, conversation_id)


@router.post(
    "/conversations/{conversation_id}/messages", summary="Send a message and get the answer"
)
def send(
    conversation_id: str,
    body: SendIn,
    session: DbSession,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> Exchange:
    return service.send(
        session,
        settings,
        answers,
        generations,
        conversation_id,
        body.text,
        body.knowledge_ids,
        allowed=body.allowed,
        send_once=body.send_once,
        mode=body.knowledge_mode,
        collection=body.collection,
        search_id=body.search_id,
        attachment_ids=body.attachment_ids,
        prepared_id=body.prepared_id,
    )


@router.post(
    "/conversations/{conversation_id}/search/suggest",
    summary="Ask the conversation's model what to search the web for (nothing is searched yet)",
)
def suggest_searches(
    conversation_id: str,
    body: SuggestIn,
    session: DbSession,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> SuggestOut:
    with generations.first():  # the start of the person's question: the background gives way
        return service.suggest_searches(
            session,
            settings,
            answers,
            conversation_id,
            body.text,
            body.search_id,
            body.allowed,
            body.send_once,
            body.knowledge_ids,
        )


@router.post(
    "/conversations/{conversation_id}/search/run",
    summary="Search the web for exactly the words the person checked",
)
def run_searches(
    conversation_id: str, body: RunIn, session: DbSession, client: SearchClient
) -> RunOut:
    return service.run_searches(session, conversation_id, body.search_id, body.words, client)


@router.post(
    "/conversations/{conversation_id}/messages/stream",
    summary="Send a message; the answer streams as Server-Sent Events",
    response_class=StreamingResponse,
    responses=STREAM_RESPONSES,
)
def send_stream(
    conversation_id: str,
    body: SendIn,
    db: Db,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> StreamingResponse:
    frames = service.stream_send(
        db,
        settings,
        answers,
        generations,
        conversation_id,
        body.text,
        body.knowledge_ids,
        allowed=body.allowed,
        send_once=body.send_once,
        mode=body.knowledge_mode,
        collection=body.collection,
        attachment_ids=body.attachment_ids,
        prepared_id=body.prepared_id,
    )
    return StreamingResponse(frames, media_type="text/event-stream", headers=SSE_HEADERS)


@router.post(
    "/conversations/{conversation_id}/regenerate", summary="Answer the last question again"
)
def regenerate(
    conversation_id: str,
    session: DbSession,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
    body: RegenerateIn | None = None,
) -> Exchange:
    allowed = body.allowed if body else False
    return service.regenerate(
        session,
        settings,
        answers,
        generations,
        conversation_id,
        allowed=allowed,
        knowledge_ids=body.knowledge_ids if body else None,
        send_once=body.send_once if body else None,
        mode=body.knowledge_mode if body else None,
        collection=body.collection if body else None,
        search_id=body.search_id if body else None,
        prepared_id=body.prepared_id if body else None,
    )


@router.post(
    "/conversations/{conversation_id}/regenerate/stream",
    summary="Answer the last question again, streamed as Server-Sent Events",
    response_class=StreamingResponse,
    responses=STREAM_RESPONSES,
)
def regenerate_stream(
    conversation_id: str,
    db: Db,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
    body: RegenerateIn | None = None,
) -> StreamingResponse:
    allowed = body.allowed if body else False
    frames = service.stream_regenerate(
        db,
        settings,
        answers,
        generations,
        conversation_id,
        allowed=allowed,
        knowledge_ids=body.knowledge_ids if body else None,
        send_once=body.send_once if body else None,
        mode=body.knowledge_mode if body else None,
        collection=body.collection if body else None,
        search_id=body.search_id if body else None,
        prepared_id=body.prepared_id if body else None,
    )
    return StreamingResponse(frames, media_type="text/event-stream", headers=SSE_HEADERS)


@router.post(
    "/conversations/{conversation_id}/stop",
    summary="Stop the answer being generated; the words so far are kept",
)
def stop(conversation_id: str, generations: GenerationsDep) -> MessageOut:
    return service.stop(generations, conversation_id)


@router.get(
    "/conversations/{conversation_id}/summary",
    summary="The summary of the earlier part of a long conversation; null while it fits (M-07)",
)
def conversation_summary(conversation_id: str, session: DbSession) -> SummaryOut | None:
    return service.summary_of(session, conversation_id)


@router.get(
    "/conversations/{conversation_id}/generation", summary="Whether an answer is being generated"
)
def generation(
    conversation_id: str, session: DbSession, generations: GenerationsDep
) -> GenerationOut:
    return service.generation_state(session, generations, conversation_id)


@router.post(
    "/conversations/{conversation_id}/continue-locally",
    summary="Move to Local and continue an interrupted answer or send the pending message",
)
def continue_locally(
    conversation_id: str,
    body: ContinueIn,
    session: DbSession,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> ContinueOut:
    return service.continue_locally(
        session,
        settings,
        answers,
        generations,
        conversation_id,
        body.partial_message_id,
        body.text,
    )


@router.post(
    "/conversations/{conversation_id}/masking/preview",
    summary="What a send, Ask again or move would send to a cloud model, with what is hidden",
)
def masking_preview(
    conversation_id: str, body: MaskPreviewIn, session: DbSession, answers: Answers
) -> MaskPreviewOut:
    return service.masking_preview(session, answers, conversation_id, body)


@router.put(
    "/conversations/{conversation_id}/masking/choices",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Always send a detail in this conversation, or hide it (Hide this)",
)
def masking_choice(conversation_id: str, body: MaskChoiceIn, session: DbSession) -> None:
    service.masking_choice(session, conversation_id, body.value, body.choice)


@router.put(
    "/conversations/{conversation_id}/masking/copies",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Hide one copy of a name typed in lower case, or send it as written",
)
def masking_copy(conversation_id: str, body: MaskCopyIn, session: DbSession) -> None:
    service.masking_copy(session, conversation_id, body.id, body.hide)


@router.get(
    "/conversations/{conversation_id}/messages/{message_id}/masking",
    summary="What a message looked like when it went to a cloud model",
)
def masking_record(conversation_id: str, message_id: str, session: DbSession) -> MaskRecordOut:
    return masking.record_out(session, conversation_id, message_id)


@router.get("/providers/status", summary="Whether Local and Company can answer now")
def providers_status(
    session: DbSession, settings: AppSettings, answers: Answers
) -> ProvidersStatus:
    return service.providers_status(session, settings, answers)


@router.post(
    "/conversations/{conversation_id}/checks",
    summary="Check every matching file for a question across many files, in the background",
)
def start_check(
    conversation_id: str, body: CheckIn, session: DbSession, generations: GenerationsDep
) -> CheckOut:
    return service.start_check(session, generations, conversation_id, body.message_id)


@router.get(
    "/conversations/{conversation_id}/checks",
    summary="Checks across many files: progress and what each found",
)
def list_checks(
    conversation_id: str, session: DbSession, generations: GenerationsDep
) -> list[CheckOut]:
    return service.list_checks(session, generations, conversation_id)


@router.post(
    "/conversations/{conversation_id}/checks/{check_id}/stop",
    summary="Stop a check; what it found is kept",
)
def stop_check(
    conversation_id: str, check_id: str, session: DbSession, generations: GenerationsDep
) -> CheckOut:
    return service.stop_check(session, generations, conversation_id, check_id)


@router.put(
    "/conversations/{conversation_id}/messages/{message_id}/added",
    summary="Send an answer written from documents to another model too, or keep it back",
)
def add_answer(
    conversation_id: str, message_id: str, body: AddAnswerIn, session: DbSession
) -> MessageOut:
    return service.add_answer(session, conversation_id, message_id, body.added)


# ------------------------------------------------------------------ Documents as output v1.0
@router.post(
    "/conversations/{conversation_id}/documents/intent",
    summary="What a message asks for: a document, a change to one, or nothing (word rule, B7)",
)
def document_intent(
    conversation_id: str, body: DocumentIntentIn, session: DbSession
) -> DocumentIntentOut:
    return drafting.intent(session, conversation_id, body.text)


@router.post(
    "/conversations/{conversation_id}/documents/plan",
    summary="Plan a document before anything is written (F4); the model says if a file is wanted",
)
def document_plan(
    conversation_id: str,
    body: DocumentPlanIn,
    session: DbSession,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> DocumentPlanOut:
    return drafting.plan(session, settings, answers, generations, conversation_id, body)


@router.post(
    "/conversations/{conversation_id}/documents/estimate",
    summary="The requests a document needs and their estimated cost, for Allow once (R4)",
)
def document_estimate(
    conversation_id: str,
    body: DocumentEstimateIn,
    session: DbSession,
    settings: AppSettings,
    answers: Answers,
) -> DocumentEstimateOut:
    return drafting.estimate(
        session, settings, answers, conversation_id, body.kind, body.sections, body.text
    )


@router.put(
    "/documents/{document_id}/plan",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="The plan as the person changed it before Write (F4)",
)
def document_plan_update(
    document_id: str, body: DocumentPlanUpdateIn, session: DbSession
) -> Response:
    drafting.update_plan(session, document_id, body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/documents/{document_id}/write",
    summary="Write the parts not written yet (Write, Continue); progress streams as events",
    response_class=StreamingResponse,
    responses=STREAM_RESPONSES,
)
def document_write(
    document_id: str,
    body: DocumentWriteIn,
    db: Db,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> StreamingResponse:
    frames = drafting.stream_write(
        db, settings, answers, generations, document_id, body.allowed, body.send_once
    )
    return StreamingResponse(frames, media_type="text/event-stream", headers=SSE_HEADERS)


@router.post(
    "/documents/{document_id}/change",
    summary="Change a document by asking (F10): only that part is written again",
    response_class=StreamingResponse,
    responses=STREAM_RESPONSES,
)
def document_change(
    document_id: str,
    body: DocumentChangeIn,
    db: Db,
    settings: AppSettings,
    answers: Answers,
    generations: GenerationsDep,
) -> StreamingResponse:
    frames = drafting.stream_change(
        db, settings, answers, generations, document_id, body.text, body.allowed, body.send_once
    )
    return StreamingResponse(frames, media_type="text/event-stream", headers=SSE_HEADERS)


@router.post(
    "/documents/{document_id}/stop",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stop writing; what is finished is kept, marked Not finished (C11)",
)
def document_stop(document_id: str, db: Db, generations: GenerationsDep) -> Response:
    drafting.stop(generations, db, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
