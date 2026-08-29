"""流程图项目的条件更新与持久化查询。"""

from datetime import datetime, timezone

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.domains.images.models import DiagramIdempotencyKey, DiagramProject, GalleryImage


class DiagramRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_projects(
        self, user_id: str | None = None, *, limit: int, offset: int
    ) -> tuple[list[DiagramProject], int]:
        stmt = select(DiagramProject)
        count_stmt = select(func.count()).select_from(DiagramProject)
        if user_id is not None:
            stmt = stmt.where(DiagramProject.user_id == user_id)
            count_stmt = count_stmt.where(DiagramProject.user_id == user_id)
        rows = list(
            self._db.scalars(
                stmt.order_by(DiagramProject.updated_at.desc()).offset(offset).limit(limit)
            ).all()
        )
        return rows, int(self._db.scalar(count_stmt) or 0)

    def get(self, project_id: str) -> DiagramProject | None:
        return self._db.get(DiagramProject, project_id)

    def add(self, row: DiagramProject) -> None:
        self._db.add(row)
        self._db.flush()

    def cas_source(self, project_id: str, expected: int, *, path: str, digest: str | None) -> bool:
        result = self._db.execute(
            update(DiagramProject)
            .where(DiagramProject.id == project_id, DiagramProject.source_version == expected)
            .values(
                source_path=path,
                source_version=DiagramProject.source_version + 1,
                source_sha256=digest,
                updated_at=datetime.now(timezone.utc),
            )
        )
        return result.rowcount == 1

    def cas_publish_project(
        self,
        project_id: str,
        *,
        expected_source: int,
        expected_publish: int,
        image_id: str,
        gallery_id: str,
        source_digest: str,
        current_image_id: str | None,
    ) -> bool:
        conditions = [
                DiagramProject.id == project_id,
                DiagramProject.source_version == expected_source,
                DiagramProject.publish_version == expected_publish,
        ]
        if current_image_id is None:
            conditions.append(DiagramProject.published_image_id.is_(None))
        else:
            conditions.extend(
                [
                    DiagramProject.published_image_id == current_image_id,
                    DiagramProject.published_gallery_id == gallery_id,
                ]
            )
        result = self._db.execute(
            update(DiagramProject)
            .where(*conditions)
            .values(
                published_image_id=image_id,
                published_gallery_id=gallery_id,
                published_source_version=expected_source,
                published_source_sha256=source_digest,
                publish_version=DiagramProject.publish_version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        return result.rowcount == 1

    def cas_image_content(
        self,
        image_id: str,
        expected_content: int,
        *,
        path: str,
        size: int,
        digest: str,
        name: str,
    ) -> bool:
        result = self._db.execute(
            update(GalleryImage)
            .where(GalleryImage.id == image_id, GalleryImage.content_version == expected_content)
            .values(
                path=path,
                size=size,
                sha256=digest,
                name=name,
                content_version=GalleryImage.content_version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        return result.rowcount == 1

    def detach_by_image_ids(self, image_ids: list[str]) -> int:
        if not image_ids:
            return 0
        result = self._db.execute(
            update(DiagramProject)
            .where(DiagramProject.published_image_id.in_(image_ids))
            .values(
                published_image_id=None,
                published_gallery_id=None,
                published_source_version=None,
                published_source_sha256=None,
                publish_version=DiagramProject.publish_version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        return int(result.rowcount or 0)

    def detach_by_gallery(self, gallery_id: str, image_ids: list[str]) -> int:
        conditions = [DiagramProject.published_gallery_id == gallery_id]
        if image_ids:
            conditions.append(DiagramProject.published_image_id.in_(image_ids))
        result = self._db.execute(
            update(DiagramProject)
            .where(or_(*conditions))
            .values(
                published_image_id=None,
                published_gallery_id=None,
                published_source_version=None,
                published_source_sha256=None,
                publish_version=DiagramProject.publish_version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        return int(result.rowcount or 0)

    def get_idempotency(self, user_id: str, project_id: str, key: str) -> DiagramIdempotencyKey | None:
        stmt = select(DiagramIdempotencyKey).where(
            DiagramIdempotencyKey.user_id == user_id,
            DiagramIdempotencyKey.project_id == project_id,
            DiagramIdempotencyKey.key == key,
        )
        return self._db.scalars(stmt).first()

    def clear_idempotency(self, row: DiagramIdempotencyKey) -> None:
        self._db.execute(delete(DiagramIdempotencyKey).where(DiagramIdempotencyKey.id == row.id))
