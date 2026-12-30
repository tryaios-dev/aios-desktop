"""chats.db access for projects and the rows a project owns (conversations, messages, summaries)."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aios_backend.apps.projects.models import ProjectPackage
from db import lookups, outbox
from db.models import (
    Conversation,
    EvidenceOutbox,
    Message,
    MessageSource,
    Project,
    Summary,
    Workspace,
)

record_event = outbox.record


def list_workspaces(session: Session) -> Sequence[Workspace]:
    return session.scalars(select(Workspace).order_by(Workspace.created_at, Workspace.id)).all()


def get_workspace(session: Session, workspace_id: str) -> Workspace | None:
    return session.get(Workspace, workspace_id)


def first_workspace(session: Session) -> Workspace | None:
    stmt = select(Workspace).order_by(Workspace.created_at, Workspace.id).limit(1)
    return session.scalars(stmt).first()


def workspace_name_taken(session: Session, name: str, other_than: str | None = None) -> bool:
    """Names are compared without case: "Clients" and "clients" look the same in the menu."""
    stmt = select(func.count()).where(func.lower(Workspace.name) == name.lower())
    if other_than is not None:
        stmt = stmt.where(Workspace.id != other_than)
    return session.scalar(stmt) != 0


def list_projects(
    session: Session, archived: bool | None = None, workspace_id: str | None = None
) -> Sequence[Project]:
    stmt = select(Project)
    if workspace_id is not None:
        stmt = stmt.where(Project.workspace_id == workspace_id)
    if archived is not None:
        stmt = stmt.where(Project.archived.is_(archived))
    return session.scalars(stmt.order_by(Project.created_at.desc())).all()


def get_project(session: Session, project_id: str) -> Project | None:
    return session.get(Project, project_id)


def name_taken(session: Session, name: str, workspace_id: str) -> bool:
    """A project name only has to be new inside its own workspace."""
    stmt = select(func.count()).where(Project.name == name, Project.workspace_id == workspace_id)
    return session.scalar(stmt) != 0


def add(session: Session, *rows: object) -> None:
    session.add_all(rows)
    session.flush()


def delete_project(session: Session, project: Project) -> None:
    session.delete(project)  # conversations, messages and summaries go by ON DELETE CASCADE
    session.flush()


def conversations(session: Session, project_id: str) -> Sequence[Conversation]:
    stmt = select(Conversation).where(Conversation.project_id == project_id)
    return session.scalars(stmt.order_by(Conversation.created_at)).all()


def messages(session: Session, conversation_id: str) -> Sequence[Message]:
    stmt = select(Message).where(Message.conversation_id == conversation_id)
    return session.scalars(stmt.order_by(Message.position)).all()


def summaries(session: Session, conversation_id: str) -> Sequence[Summary]:
    stmt = select(Summary).where(Summary.conversation_id == conversation_id)
    return session.scalars(stmt.order_by(Summary.created_at)).all()


def copy_sources(session: Session, to: dict[str, str]) -> None:
    """The passages answers were written from, for their copies (``to``: old id -> new id)."""
    rows = select(MessageSource).where(MessageSource.message_id.in_(to))
    for s in session.scalars(rows).all():
        session.add(
            MessageSource(
                message_id=to[s.message_id],
                doc_id=s.doc_id,
                n=s.n,
                page=s.page,
                place=s.place,
                text=s.text,
            )
        )
    session.flush()


def evidence_seq(session: Session, outbox_id: int) -> int | None:
    row = session.get(EvidenceOutbox, outbox_id)
    return None if row is None else row.seq


default_model_id = lookups.default_model_id
model_reference = lookups.model_reference


def stream_id(session: Session) -> str | None:
    identity = lookups.store_identity(session)
    return identity[0] if identity else None


def any_id_exists(
    session: Session, project_id: str, conversation_ids: set[str], item_ids: set[str]
) -> bool:
    """Whether a package's identifiers would collide with rows already in this store."""
    if session.get(Project, project_id) is not None:
        return True
    if conversation_ids and session.scalar(
        select(func.count()).where(Conversation.id.in_(conversation_ids))
    ):
        return True
    if not item_ids:
        return False
    if session.scalar(select(func.count()).where(Message.id.in_(item_ids))):
        return True
    return bool(session.scalar(select(func.count()).where(Summary.id.in_(item_ids))))


def packages(session: Session, project_id: str) -> Sequence[ProjectPackage]:
    stmt = select(ProjectPackage).where(ProjectPackage.project_id == project_id)
    return session.scalars(stmt.order_by(ProjectPackage.id.desc())).all()


def imported_before(session: Session, package_id: str) -> bool:
    stmt = select(ProjectPackage.id).where(
        ProjectPackage.package_id == package_id, ProjectPackage.direction == "import"
    )
    return session.scalars(stmt.limit(1)).first() is not None
