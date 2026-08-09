"""知识条目活动引用：项目/节点白名单占用检查。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.outline.models import OutlineNode, OutlineNodeKnowledgeRef
from app.domains.projects.models import Project, ProjectKnowledgeRef


def list_active_knowledge_references(db: Session, knowledge_item_id: str) -> list[dict]:
    """返回仍占用该资料的项目/章节策略位置（不含历史证据快照）。"""
    locations: list[dict] = []

    project_rows = db.execute(
        select(ProjectKnowledgeRef, Project)
        .join(Project, Project.id == ProjectKnowledgeRef.project_id)
        .where(ProjectKnowledgeRef.knowledge_item_id == knowledge_item_id)
        .order_by(Project.title.asc())
    ).all()
    for _ref, project in project_rows:
        locations.append(
            {
                "kind": "project",
                "project_id": project.id,
                "project_title": project.title,
                "node_id": None,
                "node_title": None,
            }
        )

    node_rows = db.execute(
        select(OutlineNodeKnowledgeRef, OutlineNode, Project)
        .join(OutlineNode, OutlineNode.id == OutlineNodeKnowledgeRef.outline_node_id)
        .join(Project, Project.id == OutlineNode.project_id)
        .where(OutlineNodeKnowledgeRef.knowledge_item_id == knowledge_item_id)
        .order_by(Project.title.asc(), OutlineNode.sort.asc())
    ).all()
    for _ref, node, project in node_rows:
        locations.append(
            {
                "kind": "outline_node",
                "project_id": project.id,
                "project_title": project.title,
                "node_id": node.id,
                "node_title": node.title,
            }
        )
    return locations
