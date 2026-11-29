"""I2 图库元数据：编辑、检索、批量标签、使用位置。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.domains.admin.models import ActivityLog
from app.domains.auth.enums import UserRole
from app.domains.images.metadata import normalize_tags
from app.domains.images.models import GalleryImage, ImageGallery
from tests.auth_helpers import create_user, login_token
from tests.test_chapters import _seed_outline_leaves
from tests.test_images import _tiny_png_bytes, _upload_gallery_image, client  # noqa: F401

PWD = "Passw0rd1"


def _headers(client: TestClient, username: str, role: str = UserRole.WORKER.value) -> dict[str, str]:
    factory = client.sync_session_factory  # type: ignore[attr-defined]
    session = factory()
    try:
        create_user(session, username, role, password=PWD)
    finally:
        session.close()
    return {"Authorization": f"Bearer {login_token(client, username, PWD)}"}


def _upload(client: TestClient, headers: dict[str, str], gallery_id: str, name: str) -> str:
    resp = client.post(
        f"/api/v1/images/galleries/{gallery_id}/images",
        headers=headers,
        files={"file": (f"{name}.png", _tiny_png_bytes(), "image/png")},
    )
    assert resp.status_code == 200
    return resp.json()["data"]["id"]


def _seed_system_image(client: TestClient, name: str = "系统预置图") -> str:
    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        gallery = ImageGallery(id=str(uuid4()), user_id=None, name="系统图库", scope="system")
        image = GalleryImage(
            id=str(uuid4()),
            gallery_id=gallery.id,
            user_id=None,
            name=name,
            path="galleries/_system/沥青/x.png",
            size=10,
            status="ready",
            category="沥青",
        )
        session.add(gallery)
        session.flush()
        session.add(image)
        session.commit()
        return image.id
    finally:
        session.close()


def _search(client: TestClient, headers: dict[str, str], **params: object) -> dict:
    resp = client.get("/api/v1/images/images", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ([" 沥青  路面 ", "沥青 路面", "ABC", "abc", "", "  "], ["沥青 路面", "abc"]),
        ([], []),
        (["B", "a", "b"], ["b", "a"]),
    ],
)
def test_normalize_tags(raw: list[str], expected: list[str]) -> None:
    assert normalize_tags(raw) == expected


def test_update_metadata_normalizes_tags_and_writes_activity(client: TestClient) -> None:
    headers = _headers(client, "meta_owner")
    gallery_id, image_id = _upload_gallery_image(client, headers)

    resp = client.patch(
        f"/api/v1/images/images/{image_id}",
        headers=headers,
        json={
            "name": "  摊铺机  ",
            "description": "现场摊铺作业",
            "category": "设备",
            "tags": [" 沥青  摊铺 ", "沥青 摊铺", "Paver", ""],
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["name"] == "摊铺机"
    assert data["description"] == "现场摊铺作业"
    assert data["category"] == "设备"
    assert sorted(data["tags"]) == ["paver", "沥青 摊铺"]
    assert data["usage_count"] == 0

    # 未出现的字段不动；description 传 null 表示清空
    partial = client.patch(
        f"/api/v1/images/images/{image_id}", headers=headers, json={"description": None}
    )
    assert partial.status_code == 200
    body = partial.json()["data"]
    assert body["description"] is None
    assert body["name"] == "摊铺机"
    assert body["category"] == "设备"
    assert len(body["tags"]) == 2

    session = client.sync_session_factory()  # type: ignore[attr-defined]
    try:
        actions = list(session.scalars(select(ActivityLog.action)).all())
    finally:
        session.close()
    assert actions.count("gallery_image.update") == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "   "},
        {"tags": [f"t{i}" for i in range(11)]},
        {"tags": ["x" * 21]},
    ],
)
def test_update_metadata_rejects_invalid_payload(client: TestClient, payload: dict) -> None:
    headers = _headers(client, "meta_invalid")
    _gallery_id, image_id = _upload_gallery_image(client, headers)
    resp = client.patch(f"/api/v1/images/images/{image_id}", headers=headers, json=payload)
    assert resp.status_code == 422


def test_update_metadata_permissions(client: TestClient) -> None:
    owner = _headers(client, "meta_perm_owner")
    other = _headers(client, "meta_perm_other")
    viewer = _headers(client, "meta_perm_viewer", UserRole.VIEWER.value)
    admin = _headers(client, "meta_perm_admin", UserRole.ADMIN.value)
    _gallery_id, image_id = _upload_gallery_image(client, owner)
    system_image_id = _seed_system_image(client)
    url = f"/api/v1/images/images/{image_id}"

    assert client.patch(url, headers=other, json={"name": "偷改"}).status_code == 404
    assert client.patch(url, headers=viewer, json={"name": "偷改"}).status_code == 403
    assert client.patch(url, headers=admin, json={"name": "管理员改"}).status_code == 200

    # 系统预置图对任何角色均只读
    for who in (owner, admin):
        denied = client.patch(
            f"/api/v1/images/images/{system_image_id}", headers=who, json={"tags": ["x"]}
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == 40385


def test_search_matches_fields_filters_sort_and_pagination(client: TestClient) -> None:
    headers = _headers(client, "meta_search")
    gallery_id, first = _upload_gallery_image(client, headers)
    second = _upload(client, headers, gallery_id, "bbb")
    third = _upload(client, headers, gallery_id, "ccc")
    for image_id, body in (
        (first, {"name": "摊铺机", "description": "夜间作业", "tags": ["设备"], "category": "施工"}),
        (second, {"name": "压路机", "tags": ["设备", "钢轮"]}),
        (third, {"name": "实验室", "description": "针入度仪", "category": "检测"}),
    ):
        assert client.patch(f"/api/v1/images/images/{image_id}", headers=headers, json=body).status_code == 200

    names = lambda data: [i["name"] for i in data["items"]]  # noqa: E731
    assert names(_search(client, headers, q="摊铺")) == ["摊铺机"]  # 名称
    assert names(_search(client, headers, q="针入度")) == ["实验室"]  # 说明
    assert names(_search(client, headers, q="钢轮")) == ["压路机"]  # 标签
    assert names(_search(client, headers, q="检测")) == ["实验室"]  # 分类
    assert _search(client, headers, q="不存在")["total"] == 0
    # LIKE 通配符按字面匹配
    assert _search(client, headers, q="%")["total"] == 0

    assert sorted(names(_search(client, headers, tag="设备"))) == ["压路机", "摊铺机"]
    assert names(_search(client, headers, category="施工")) == ["摊铺机"]
    assert names(_search(client, headers, gallery_id=gallery_id, sort="name")) == sorted(
        ["摊铺机", "压路机", "实验室"]
    )

    page = _search(client, headers, sort="name", limit=2, offset=2)
    assert page["total"] == 3
    assert len(page["items"]) == 1

    facets = client.get("/api/v1/images/facets", headers=headers).json()["data"]
    assert facets["tags"][0] == {"tag": "设备", "count": 2}
    assert facets["categories"] == ["施工", "检测"]


def test_search_never_leaks_other_users_private_images(client: TestClient) -> None:
    alice = _headers(client, "meta_alice")
    bob = _headers(client, "meta_bob")
    gallery_id, image_id = _upload_gallery_image(client, alice)
    client.patch(
        f"/api/v1/images/images/{image_id}",
        headers=alice,
        json={"name": "机密图", "tags": ["secret"]},
    )

    assert _search(client, alice, q="机密")["total"] == 1
    assert _search(client, bob, q="机密")["total"] == 0
    assert _search(client, bob, tag="secret")["total"] == 0
    assert client.get("/api/v1/images/facets", headers=bob).json()["data"]["tags"] == []
    assert client.get("/api/v1/images/images", headers=bob, params={"gallery_id": gallery_id}).status_code == 404
    insert_panel = client.get("/api/v1/images/search", headers=bob, params={"q": "机密"})
    assert insert_panel.json()["data"] == []


def test_batch_tags_adds_removes_and_is_atomic(client: TestClient) -> None:
    headers = _headers(client, "meta_batch")
    gallery_id, first = _upload_gallery_image(client, headers)
    second = _upload(client, headers, gallery_id, "bbb")
    system_image_id = _seed_system_image(client)
    client.patch(f"/api/v1/images/images/{first}", headers=headers, json={"tags": ["旧", "保留"]})

    resp = client.post(
        "/api/v1/images/images/batch-tags",
        headers=headers,
        json={"image_ids": [first, second, first], "add_tags": [" 新 ", "新"], "remove_tags": ["旧"]},
    )
    assert resp.status_code == 200, resp.text
    by_id = {i["id"]: i for i in resp.json()["data"]}
    assert sorted(by_id[first]["tags"]) == ["保留", "新"]
    assert by_id[second]["tags"] == ["新"]

    # 含系统图时整体失败，已有图片不被改动
    denied = client.post(
        "/api/v1/images/images/batch-tags",
        headers=headers,
        json={"image_ids": [first, system_image_id], "add_tags": ["x"]},
    )
    assert denied.status_code == 403
    assert _search(client, headers, tag="x")["total"] == 0

    # 超出单图 10 个标签
    client.patch(
        f"/api/v1/images/images/{second}",
        headers=headers,
        json={"tags": [f"t{i}" for i in range(9)]},
    )
    over = client.post(
        "/api/v1/images/images/batch-tags",
        headers=headers,
        json={"image_ids": [second], "add_tags": ["a", "b"]},
    )
    assert over.status_code == 400
    assert over.json()["code"] == 40091

    empty = client.post(
        "/api/v1/images/images/batch-tags", headers=headers, json={"image_ids": [first]}
    )
    assert empty.status_code == 422


def test_usage_locations_and_counts_are_scoped_to_accessible_projects(client: TestClient) -> None:
    owner = _headers(client, "meta_usage_owner")
    other = _headers(client, "meta_usage_other")
    admin = _headers(client, "meta_usage_admin", UserRole.ADMIN.value)
    project_id, _parent_id, _leaf_id = _seed_outline_leaves(client, owner)
    system_image_id = _seed_system_image(client)
    _gallery_id, own_image_id = _upload_gallery_image(client, owner)

    chapters = client.get(f"/api/v1/projects/{project_id}/chapters", headers=owner)
    chapter_id = chapters.json()["data"]["chapters"][0]["id"]
    md = (
        f"![a](/api/v1/images/images/{system_image_id}/file)\n"
        f"![b](/api/v1/images/images/{own_image_id}/file)"
    )
    patched = client.patch(
        f"/api/v1/projects/{project_id}/chapters/{chapter_id}",
        headers=owner,
        json={"content_md": md, "expected_version": 1},
    )
    assert patched.status_code == 200

    # 所有者与 admin 能看到使用位置；他人对同一张系统图看不到别人项目
    owner_refs = client.get(f"/api/v1/images/images/{system_image_id}/references", headers=owner)
    items = owner_refs.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["project_id"] == project_id
    assert items[0]["outline_path"] and items[0]["outline_path"][-1] == items[0]["chapter_title"]
    admin_refs = client.get(f"/api/v1/images/images/{system_image_id}/references", headers=admin)
    assert len(admin_refs.json()["data"]["items"]) == 1
    other_refs = client.get(f"/api/v1/images/images/{system_image_id}/references", headers=other)
    assert other_refs.status_code == 200
    assert other_refs.json()["data"]["items"] == []

    owner_list = {i["id"]: i["usage_count"] for i in _search(client, owner)["items"]}
    other_list = {i["id"]: i["usage_count"] for i in _search(client, other)["items"]}
    assert owner_list[system_image_id] == 1
    assert owner_list[own_image_id] == 1
    assert other_list[system_image_id] == 0

    # unused_only 与可见范围口径一致
    assert system_image_id not in {i["id"] for i in _search(client, owner, unused_only=True)["items"]}
    assert system_image_id in {i["id"] for i in _search(client, other, unused_only=True)["items"]}

    # 删除保护提示指向使用位置
    deleted = client.delete(f"/api/v1/images/images/{own_image_id}", headers=owner)
    assert deleted.status_code == 409
    assert "使用位置" in deleted.json()["message"]
