"""Job HTTP 接口。"""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
from app.domains.jobs.errors import JobNotFoundError
from app.domains.jobs.service import JobService
from app.domains.jobs.sse import iter_job_status_events

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}")
def get_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = JobService(db).get_job_for_user(user.id, job_id)
    return success(data=data.model_dump(mode="json"))


@router.post(
    "/{job_id}/cancel",
    summary="请求取消任务",
    description=(
        "协作取消：仅任务属主、且状态为 pending/running 可调用。"
        "pending 立即置 failed（error「用户取消」）；running 置 cancel_requested，"
        "由 write_chapters 等处理器在**叶子节点循环间隙**检查后终止。"
        "**单次 LLM 调用不可中断。** 终端态保持 FAILED，不新增 CANCELLED。"
    ),
)
def cancel_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = JobService(db).request_cancel(user.id, job_id)
    return success(data=data.model_dump(mode="json"))


@router.get("/{job_id}/events")
def stream_job_events(
    job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    # 先校验可见性，避免对不存在任务开流
    try:
        JobService(db).get_job_for_user(user.id, job_id)
    except JobNotFoundError:
        raise

    def _generate():
        try:
            yield from iter_job_status_events(db, user.id, job_id)
        except JobNotFoundError:
            return

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
