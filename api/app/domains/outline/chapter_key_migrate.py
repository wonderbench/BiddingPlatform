"""chapter_key 迁移清洗：消费式配对方向与 L1，供 Alembic m39/m40 复用。"""

from __future__ import annotations

from uuid import uuid4

import sqlalchemy as sa


def joint_clean_chapter_keys(conn) -> None:
    """消费式配对方向与 L1，写入相同 canonical key，并消除项目内重复。"""
    dirs = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_directions ORDER BY project_id, sort, id"
        )
    ).fetchall()
    l1_rows = conn.execute(
        sa.text(
            "SELECT id, project_id, sort, title, chapter_key "
            "FROM outline_nodes WHERE level = 1 ORDER BY project_id, sort, id"
        )
    ).fetchall()

    dirs_by_proj: dict[str, list] = {}
    for row in dirs:
        dirs_by_proj.setdefault(row.project_id, []).append(row)
    l1_by_proj: dict[str, list] = {}
    for row in l1_rows:
        l1_by_proj.setdefault(row.project_id, []).append(row)

    project_ids = set(dirs_by_proj) | set(l1_by_proj)
    for pid in project_ids:
        dlist = list(dirs_by_proj.get(pid) or [])
        nlist = list(l1_by_proj.get(pid) or [])
        used_d: set[str] = set()
        used_n: set[str] = set()
        pairs: list[tuple[object, object, str]] = []

        def _take_dir(pred):
            for d in dlist:
                if d.id in used_d:
                    continue
                if pred(d):
                    used_d.add(d.id)
                    return d
            return None

        for n in nlist:
            ck = (n.chapter_key or "").strip()
            if not ck or n.id in used_n:
                continue
            d = _take_dir(lambda x, key=ck: (x.chapter_key or "").strip() == key)
            if d is not None:
                used_n.add(n.id)
                pairs.append((d, n, ck))

        for n in nlist:
            if n.id in used_n:
                continue
            title = (n.title or "").strip()
            if not title:
                continue
            d = _take_dir(lambda x, t=title: (x.title or "").strip() == t)
            if d is None:
                continue
            used_n.add(n.id)
            ck = (d.chapter_key or "").strip() or (n.chapter_key or "").strip() or str(uuid4())
            pairs.append((d, n, ck))

        for n in nlist:
            if n.id in used_n:
                continue
            same = [
                d
                for d in dlist
                if d.id not in used_d and int(d.sort) == int(n.sort)
            ]
            if len(same) != 1:
                continue
            d = same[0]
            used_d.add(d.id)
            used_n.add(n.id)
            ck = (d.chapter_key or "").strip() or (n.chapter_key or "").strip() or str(uuid4())
            pairs.append((d, n, ck))

        rest_d = [d for d in dlist if d.id not in used_d]
        rest_n = [n for n in nlist if n.id not in used_n]
        while rest_d and rest_n:
            d = rest_d.pop(0)
            n = rest_n.pop(0)
            used_d.add(d.id)
            used_n.add(n.id)
            ck = (d.chapter_key or "").strip() or (n.chapter_key or "").strip() or str(uuid4())
            pairs.append((d, n, ck))

        for d in dlist:
            if d.id in used_d:
                continue
            ck = (d.chapter_key or "").strip() or str(uuid4())
            pairs.append((d, None, ck))
        for n in nlist:
            if n.id in used_n:
                continue
            ck = (n.chapter_key or "").strip() or str(uuid4())
            pairs.append((None, n, ck))

        seen: set[str] = set()
        for d, n, ck in pairs:
            key = ck
            if key in seen:
                key = str(uuid4())
            seen.add(key)
            if d is not None:
                conn.execute(
                    sa.text("UPDATE outline_directions SET chapter_key = :ck WHERE id = :id"),
                    {"ck": key, "id": d.id},
                )
            if n is not None:
                conn.execute(
                    sa.text("UPDATE outline_nodes SET chapter_key = :ck WHERE id = :id"),
                    {"ck": key, "id": n.id},
                )
