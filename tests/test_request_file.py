"""Comprehensive tests for the RequestFile entity end-to-end."""

import os

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.env import MAX_FILE_SIZE_MB, UPLOAD_DIR
from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.crud.request_file import RequestFileCRUD
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import RequestCreate
from src.models.categories.sqlmodels.user import User
from src.utils.current_user import CurrentUser
from src.utils.password import hash_password
from src.utils.token import create_access_token


@pytest.mark.asyncio
async def test_guest_upload_success(
    client: AsyncClient, guest_request: RequestResponse, valid_png_bytes: bytes
):
    """A guest can attach a file to their request via its tracking code.

    file_type is sniffed from content, not trusted from the client, and
    file_path is server-generated -- neither echoes what the client sent.
    """
    response = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["file_type"] == "image/png"
    assert data["original_filename"] == "test.png"
    assert data["file_path"] != "test.png"


@pytest.mark.asyncio
async def test_upload_rejects_disguised_file_type(
    client: AsyncClient, guest_request: RequestResponse
):
    """Content is sniffed from magic bytes, not trusted from the filename or
    the client-supplied Content-Type -- a renamed text file is still text."""
    response = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("fake.jpg", b"just plain text, not an image", "image/jpeg")},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "file-type-not-allowed"


@pytest.mark.asyncio
async def test_upload_rejects_oversized_file(
    client: AsyncClient,
    guest_request: RequestResponse,
    valid_png_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
):
    """Bytes past the configured ceiling are rejected mid-stream.

    MAX_FILE_SIZE_MB defaults to 10, and actually uploading 10MB+ would make
    this test slow for no benefit -- the size check doesn't care about scale.
    Instead the module-level byte ceiling (_save_upload reads it from a
    module constant, not the env var, at call time) is monkeypatched down to
    just over one read chunk (_CHUNK_SIZE = 8KB in src/crud/request_file.py).

    The payload is deliberately built to span more than one chunk: the first
    chunk that crosses the MIME-sniff threshold (261 bytes) is written
    unconditionally, before any size check -- only chunks read *after* that
    one are checked against the running total. A payload that fit entirely in
    that first chunk would slip past a low monkeypatched limit without ever
    tripping the check, which would make this test pass for the wrong reason.
    """
    small_limit = 8192 + 100  # a bit over one _CHUNK_SIZE
    assert small_limit < MAX_FILE_SIZE_MB * 1024 * 1024, (
        "the patched ceiling must actually be lower than the real one"
    )
    monkeypatch.setattr("src.crud.request_file._MAX_FILE_SIZE_BYTES", small_limit)

    oversized_content = valid_png_bytes + b"\x00" * (small_limit * 2)

    response = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("big.png", oversized_content, "image/png")},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "file-too-large"


@pytest.mark.asyncio
async def test_upload_nonexistent_request_404(
    client: AsyncClient, valid_png_bytes: bytes
):
    response = await client.post(
        "/request/tracking/NONEXISTENT-CODE/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "request-not-found"


@pytest.mark.asyncio
async def test_guest_list_and_download(
    client: AsyncClient, guest_request: RequestResponse, valid_png_bytes: bytes
):
    upload_res = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200
    request_file_id = upload_res.json()["id"]

    list_res = await client.get(
        f"/request/tracking/{guest_request.tracking_code}/files"
    )
    assert list_res.status_code == 200
    files = list_res.json()
    assert len(files) == 1
    assert files[0]["id"] == request_file_id

    download_res = await client.get(
        f"/request/tracking/{guest_request.tracking_code}"
        f"/files/{request_file_id}/download"
    )
    assert download_res.status_code == 200
    assert download_res.headers["content-type"] == "image/png"
    assert download_res.content == valid_png_bytes


@pytest.mark.asyncio
async def test_download_wrong_tracking_code_404(
    client: AsyncClient, db_session: AsyncSession, valid_png_bytes: bytes
):
    """Holding one tracking code must not let a guest fetch another request's
    file by id -- see download_request_file_by_tracking_code's docstring."""
    request_a = await RequestCRUD.create_request(
        RequestCreate(guest_name="Guest A", description="Request A"), db_session
    )
    request_b = await RequestCRUD.create_request(
        RequestCreate(guest_name="Guest B", description="Request B"), db_session
    )

    upload_res = await client.post(
        f"/request/tracking/{request_a.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200
    request_file_id = upload_res.json()["id"]

    download_res = await client.get(
        f"/request/tracking/{request_b.tracking_code}/files/{request_file_id}/download"
    )
    assert download_res.status_code == 404


@pytest.mark.asyncio
async def test_admin_can_delete_request_file(
    admin_client: AsyncClient,
    client: AsyncClient,
    db_session: AsyncSession,
    guest_request: RequestResponse,
    valid_png_bytes: bytes,
):
    """An administrator can delete any file; a soft-deleted file is no
    longer returned by RequestFileCRUD.read_request_file. There is no GET
    endpoint for a single file, so the CRUD function is called directly.
    """
    upload_res = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200
    request_file_id = upload_res.json()["id"]

    delete_res = await admin_client.delete(f"/request_file/{request_file_id}")
    assert delete_res.status_code == 200
    assert delete_res.json()["message"] == "requestfile-deleted"

    admin_user = CurrentUser(id="irrelevant-for-admin-scope", role=Role.ADMINISTRATOR)
    read_again = await RequestFileCRUD.read_request_file(
        request_file_id, db_session, admin_user
    )
    assert read_again is None


@pytest.mark.asyncio
async def test_delete_leaves_file_on_disk(
    admin_client: AsyncClient,
    client: AsyncClient,
    guest_request: RequestResponse,
    valid_png_bytes: bytes,
):
    """Soft delete stamps deleted_at but never touches the file on disk --
    see RequestFileCRUD.delete_request_file's docstring for why."""
    upload_res = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200
    file_data = upload_res.json()
    disk_path = os.path.join(UPLOAD_DIR, file_data["file_path"])
    assert os.path.exists(disk_path)

    delete_res = await admin_client.delete(f"/request_file/{file_data['id']}")
    assert delete_res.status_code == 200

    assert os.path.exists(disk_path)


@pytest.mark.asyncio
async def test_staff_can_only_see_own_department_files(
    staff_client: AsyncClient,
    client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    valid_png_bytes: bytes,
):
    """A staff member only sees files on requests routed to their own
    department. RequestFileCRUD.read_request_files folds that scope into
    the same WHERE clause as the read itself, so an out-of-scope request_id
    behaves like an empty result, not a 404 -- see read_requests' own
    docstring in RequestCRUD for the same pattern.

    Uploads go through the unauthenticated `client` (tracking-code flow):
    staff_client is the same underlying AsyncClient with a Bearer token
    already attached by the time this test body runs, but that endpoint
    never reads Authorization, so it has no effect here.
    """
    other_department = Department(name="Other Department", is_active=True)
    db_session.add(other_department)
    await db_session.flush()

    request_own = await RequestCRUD.create_request(
        RequestCreate(
            guest_name="Guest A",
            description="Request in staff's own department",
            department_id=department.id,
        ),
        db_session,
    )
    request_other = await RequestCRUD.create_request(
        RequestCreate(
            guest_name="Guest B",
            description="Request in another department",
            department_id=other_department.id,
        ),
        db_session,
    )

    upload_own = await client.post(
        f"/request/tracking/{request_own.tracking_code}/files",
        files={"upload": ("own.png", valid_png_bytes, "image/png")},
    )
    assert upload_own.status_code == 200
    upload_other = await client.post(
        f"/request/tracking/{request_other.tracking_code}/files",
        files={"upload": ("other.png", valid_png_bytes, "image/png")},
    )
    assert upload_other.status_code == 200

    own_res = await staff_client.get(f"/request/{request_own.id}/files")
    assert own_res.status_code == 200
    assert len(own_res.json()) == 1

    other_res = await staff_client.get(f"/request/{request_other.id}/files")
    assert other_res.status_code == 200
    assert other_res.json() == []


@pytest.mark.asyncio
async def test_citizen_can_upload_and_view_own_request(
    client: AsyncClient, db_session: AsyncSession, valid_png_bytes: bytes
):
    """A signed-in citizen can upload to and list files on their own request
    through the authenticated endpoints (not the tracking-code ones)."""
    citizen = User(
        username="filecitizen",
        email="filecitizen@example.com",
        full_name="File Citizen",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(citizen)
    await db_session.flush()

    request = await RequestCRUD.create_request(
        RequestCreate(user_id=citizen.id, description="Citizen's own request"),
        db_session,
    )

    token = create_access_token(citizen.id, Role.CITIZEN)
    client.headers["Authorization"] = f"Bearer {token}"

    upload_res = await client.post(
        f"/request/{request.id}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert upload_res.status_code == 200

    list_res = await client.get(f"/request/{request.id}/files")
    assert list_res.status_code == 200
    files = list_res.json()
    assert len(files) == 1
    assert files[0]["id"] == upload_res.json()["id"]


@pytest.mark.asyncio
async def test_upload_rejects_path_traversal_filename(
    client: AsyncClient, guest_request: RequestResponse, valid_png_bytes: bytes
):
    """original_filename is stored as opaque metadata, never used to build a
    path on disk -- file_path is always a fresh uuid7 plus a server-derived
    extension, so a path-traversal-looking name can't escape UPLOAD_DIR."""
    malicious_name = "../../../etc/passwd"
    response = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": (malicious_name, valid_png_bytes, "image/png")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["original_filename"] == malicious_name
    assert malicious_name not in data["file_path"]
    assert ".." not in data["file_path"]
    assert "/" not in data["file_path"]

    upload_root = os.path.realpath(UPLOAD_DIR)
    disk_path = os.path.realpath(os.path.join(UPLOAD_DIR, data["file_path"]))
    assert os.path.commonpath([upload_root, disk_path]) == upload_root
    assert os.path.exists(disk_path)


@pytest.mark.asyncio
async def test_duplicate_filename_uploads_dont_collide(
    client: AsyncClient, guest_request: RequestResponse, valid_png_bytes: bytes
):
    """Two uploads sharing a client-supplied filename land on two distinct
    disk paths -- file_path is always a fresh uuid7, never derived from the
    client's filename."""
    first = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert first.status_code == 200
    second = await client.post(
        f"/request/tracking/{guest_request.tracking_code}/files",
        files={"upload": ("test.png", valid_png_bytes, "image/png")},
    )
    assert second.status_code == 200
    assert first.json()["file_path"] != second.json()["file_path"]

    list_res = await client.get(
        f"/request/tracking/{guest_request.tracking_code}/files"
    )
    assert list_res.status_code == 200
    assert len(list_res.json()) == 2


async def test_oversized_body_is_rejected_before_it_is_read(client: AsyncClient):
    """A body over the cap is refused without being received.

    The point is not the 413 -- the endpoint already produced one from
    upload.size. It is that the bytes never arrive: FastAPI parses multipart
    before the endpoint runs, so a check inside the endpoint happens after
    gigabytes have already been spooled to disk. This asserts the ASGI layer
    turns the request away first.
    """
    from src.constants.env import MAX_REQUEST_BODY_BYTES

    oversized = b"x" * (MAX_REQUEST_BODY_BYTES + 1024)
    response = await client.post(
        "/request/tracking/TR-DOESNTMATTER/files",
        files={"upload": ("big.png", oversized, "image/png")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "request-body-too-large"
