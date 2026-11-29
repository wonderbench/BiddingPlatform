"""章节正文 HTTP。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import ApiResponse, success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.chapters.proposal import (
    attach_pending,
    discard_pending,
    import_proposal,
    list_pending,
    preview_proposal,
)
from app.domains.chapters.lease import ChapterLeaseService
from app.domains.chapters.qc import run_chapter_qc, run_project_qc
from app.domains.chapters.schemas import (
    ChapterBatchPatchPublic,
    ChapterBatchPatchRequest,
    ChapterEditLeasePublic,
    ChapterJobResponse,
    ChapterListPublic,
    ChapterPatchRequest,
    ChapterPublic,
    ChapterQcPublic,
    ProjectQcPublic,
    ChapterRewriteRequest,
    ChapterStaleRewritePublic,
    ChapterWriteRequest,
    ImageKeywordsRequest,
    ImageKeywordsResponse,
    ProposalImportPublic,
    ProposalImportRequest,
    ProposalPendingAttachRequest,
    ProposalPendingListPublic,
    ProposalPreviewPublic,
    ProposalPreviewRequest,
    TerminologyCheckPublic,
    TerminologyCheckRequest,
    TextTransformRequest,
    TextTransformResponse,
    WriteAssistRequest,
    WriteAssistResponse,
)
from app.domains.chapters.service import ChapterService
from app.domains.knowledge.schemas import KnowledgeEvidenceListPublic

router = APIRouter(prefix="/projects", tags=["chapters"])


@router.get("/{project_id}/chapters", response_model=ApiResponse[ChapterListPublic])
def list_chapters(
    project_id: str,
    summary: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).list_chapters(user, project_id, summary=summary)
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}/chapters/batch", response_model=ApiResponse[ChapterBatchPatchPublic])
def patch_chapters_batch(
    project_id: str,
    payload: ChapterBatchPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).patch_chapters_batch(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/{project_id}/chapters/{chapter_id}", response_model=ApiResponse[ChapterPublic])
def patch_chapter(
    project_id: str,
    chapter_id: str,
    payload: ChapterPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).patch_chapter(user, project_id, chapter_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/chapters/{chapter_id}", response_model=ApiResponse[ChapterPublic])
def get_chapter(
    project_id: str,
    chapter_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).get_chapter(user, project_id, chapter_id)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{project_id}/chapters/{chapter_id}/edit-lease",
    response_model=ApiResponse[ChapterEditLeasePublic],
)
def acquire_chapter_edit_lease(
    project_id: str,
    chapter_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterLeaseService(db).acquire(user, project_id, chapter_id)
    return success(data=data.model_dump(mode="json"))


@router.delete(
    "/{project_id}/chapters/{chapter_id}/edit-lease",
    response_model=ApiResponse[ChapterEditLeasePublic],
)
def release_chapter_edit_lease(
    project_id: str,
    chapter_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterLeaseService(db).release(user, project_id, chapter_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{project_id}/chapters/{chapter_id}/knowledge-evidence", response_model=ApiResponse[KnowledgeEvidenceListPublic])
def list_chapter_knowledge_evidence(
    project_id: str,
    chapter_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).list_knowledge_evidence(user, project_id, chapter_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/chapters/terminology-check", response_model=ApiResponse[TerminologyCheckPublic])
def terminology_check(
    project_id: str,
    payload: TerminologyCheckRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).terminology_check(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/chapters/write", response_model=ApiResponse[ChapterJobResponse])
def write_chapters(
    project_id: str,
    payload: ChapterWriteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).start_write(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{project_id}/chapters/import-proposal",
    response_model=ApiResponse[ProposalImportPublic],
)
def import_proposal_markdown(
    project_id: str,
    payload: ProposalImportRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = import_proposal(db, user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{project_id}/chapters/import-proposal/preview",
    response_model=ApiResponse[ProposalPreviewPublic],
)
def preview_proposal_mapping(
    project_id: str,
    payload: ProposalPreviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = preview_proposal(db, user, project_id, payload.content_md)
    return success(data=data.model_dump(mode="json"))


@router.get(
    "/{project_id}/proposal-pending",
    response_model=ApiResponse[ProposalPendingListPublic],
)
def list_proposal_pending(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = list_pending(db, user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{project_id}/proposal-pending/{pending_id}/attach",
    response_model=ApiResponse[ProposalImportPublic],
)
def attach_proposal_pending(
    project_id: str,
    pending_id: str,
    payload: ProposalPendingAttachRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = attach_pending(db, user, project_id, pending_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/{project_id}/proposal-pending/{pending_id}", response_model=ApiResponse[None])
def discard_proposal_pending(
    project_id: str,
    pending_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    discard_pending(db, user, project_id, pending_id)
    return success(data=None)


@router.post("/{project_id}/chapters/write-assist", response_model=ApiResponse[WriteAssistResponse])
def write_assist(
    project_id: str,
    payload: WriteAssistRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).write_assist(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/chapters/text-transform", response_model=ApiResponse[TextTransformResponse])
def text_transform(
    project_id: str,
    payload: TextTransformRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).text_transform(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/chapters/image-keywords", response_model=ApiResponse[ImageKeywordsResponse])
def image_keywords(
    project_id: str,
    payload: ImageKeywordsRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).image_keywords(user, project_id, payload)
    return success(data=data.model_dump(mode="json"))

@router.post(
    "/{project_id}/chapters/rewrite-stale",
    response_model=ApiResponse[ChapterStaleRewritePublic],
)
def rewrite_stale_chapters(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).start_rewrite_stale(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/chapters/{chapter_id}/rewrite", response_model=ApiResponse[ChapterJobResponse])
def rewrite_chapter(
    project_id: str,
    chapter_id: str,
    payload: ChapterRewriteRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).start_rewrite(user, project_id, chapter_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/write/confirm", response_model=ApiResponse[ChapterListPublic])
def confirm_write(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = ChapterService(db).confirm_write(user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/{project_id}/chapters/qc", response_model=ApiResponse[ProjectQcPublic])
def project_qc(
    project_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = run_project_qc(db, user, project_id)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{project_id}/chapters/{chapter_id}/qc",
    response_model=ApiResponse[ChapterQcPublic],
)
def chapter_qc(
    project_id: str,
    chapter_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = run_chapter_qc(db, user, project_id, chapter_id)
    return success(data=data.model_dump(mode="json"))
