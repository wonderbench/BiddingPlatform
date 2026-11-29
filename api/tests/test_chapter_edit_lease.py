"""W-20：章节软编辑租约（提示并行编辑，不阻断保存）。"""
from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from app.domains.auth.enums import UserRole
from app.domains.chapters.lease import _utc_now
from app.domains.chapters.models import ChapterEditLease
from tests.auth_helpers import create_user, login_token
from tests.test_chapters import _seed_outline_leaves, _token, client  # noqa: F401


def _setup(client: TestClient) -> tuple[str, str, dict[str, str], dict[str, str]]:
    """返回 project_id、chapter_id、owner 头、admin 头。"""
    owner = {"Authorization": f"Bearer {_token(client)}"}
    project_id, _parent, _leaf = _seed_outline_leaves(client, owner)
    chapter_id = client.get(f"/api/v1/projects/{project_id}/chapters", headers=owner).json()[
        "data"
    ]["chapters"][0]["id"]
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        create_user(session, "admin_lease", UserRole.ADMIN.value, password="Passw0rd1")
    finally:
        session.close()
    admin = {"Authorization": f"Bearer {login_token(client, 'admin_lease', 'Passw0rd1')}"}
    return project_id, chapter_id, owner, admin


def _url(project_id: str, chapter_id: str) -> str:
    return f"/api/v1/projects/{project_id}/chapters/{chapter_id}/edit-lease"


def _chapter(client: TestClient, headers: dict[str, str], project_id: str) -> dict:
    return client.get(f"/api/v1/projects/{project_id}/chapters", headers=headers).json()["data"][
        "chapters"
    ][0]


def test_acquire_renew_release(client: TestClient) -> None:
    project_id, chapter_id, owner, _admin = _setup(client)
    first = client.post(_url(project_id, chapter_id), headers=owner).json()["data"]
    assert first["held_by_me"] is True and first["held_by_other"] is None
    again = client.post(_url(project_id, chapter_id), headers=owner).json()["data"]
    assert again["held_by_me"] is True
    released = client.delete(_url(project_id, chapter_id), headers=owner).json()["data"]
    assert released["held_by_me"] is False
    # 幂等
    assert client.delete(_url(project_id, chapter_id), headers=owner).status_code == 200


def test_other_user_sees_held_by_other_and_editing_by(client: TestClient) -> None:
    project_id, chapter_id, owner, admin = _setup(client)
    client.post(_url(project_id, chapter_id), headers=owner)

    got = client.post(_url(project_id, chapter_id), headers=admin).json()["data"]
    assert got["held_by_me"] is False
    assert got["held_by_other"]["username"] == "worker_chapters"

    # 列表/详情对他人可见，对持有者自己不可见
    assert _chapter(client, admin, project_id)["editing_by"]["username"] == "worker_chapters"
    detail = client.get(f"/api/v1/projects/{project_id}/chapters/{chapter_id}", headers=admin)
    assert detail.json()["data"]["editing_by"]["username"] == "worker_chapters"
    assert _chapter(client, owner, project_id)["editing_by"] is None

    # 他人释放不影响持有者
    client.delete(_url(project_id, chapter_id), headers=admin)
    assert _chapter(client, admin, project_id)["editing_by"] is not None


def test_expired_lease_is_ignored_and_taken_over(client: TestClient) -> None:
    project_id, chapter_id, owner, admin = _setup(client)
    client.post(_url(project_id, chapter_id), headers=owner)
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        row = session.get(ChapterEditLease, chapter_id)
        row.expires_at = _utc_now() - timedelta(seconds=1)
        session.commit()
    finally:
        session.close()

    assert _chapter(client, admin, project_id)["editing_by"] is None
    taken = client.post(_url(project_id, chapter_id), headers=admin).json()["data"]
    assert taken["held_by_me"] is True
    assert _chapter(client, owner, project_id)["editing_by"]["username"] == "admin_lease"


def test_expired_leases_are_purged_on_write(client: TestClient) -> None:
    project_id, chapter_id, owner, admin = _setup(client)
    client.post(_url(project_id, chapter_id), headers=owner)
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        session.get(ChapterEditLease, chapter_id).expires_at = _utc_now() - timedelta(seconds=1)
        session.commit()
    finally:
        session.close()
    client.delete(_url(project_id, chapter_id), headers=admin)  # 他人释放：只清理过期行
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        assert session.get(ChapterEditLease, chapter_id) is None
    finally:
        session.close()


def test_access_and_not_found(client: TestClient) -> None:
    project_id, chapter_id, owner, _admin = _setup(client)
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        create_user(session, "viewer_lease", UserRole.VIEWER.value, password="Passw0rd1")
        create_user(session, "worker_other", UserRole.WORKER.value, password="Passw0rd1")
    finally:
        session.close()
    viewer = {"Authorization": f"Bearer {login_token(client, 'viewer_lease', 'Passw0rd1')}"}
    stranger = {"Authorization": f"Bearer {login_token(client, 'worker_other', 'Passw0rd1')}"}

    assert client.post(_url(project_id, chapter_id), headers=viewer).status_code == 403
    assert client.post(_url(project_id, chapter_id), headers=stranger).status_code == 404
    assert client.post(_url(project_id, "no-such-chapter"), headers=owner).status_code == 404
    assert client.post(_url(project_id, chapter_id)).status_code == 401


def test_conflict_message_names_last_saver(client: TestClient) -> None:
    project_id, chapter_id, owner, admin = _setup(client)
    base = f"/api/v1/projects/{project_id}/chapters/{chapter_id}"
    saved = client.patch(
        base, headers=admin, json={"content_md": "管理员改动", "expected_version": 1}
    )
    assert saved.status_code == 200
    stale = client.patch(base, headers=owner, json={"content_md": "旧版", "expected_version": 1})
    assert stale.status_code == 409
    body = stale.json()
    assert body["code"] == 40964
    assert "admin_lease" in body["message"]
