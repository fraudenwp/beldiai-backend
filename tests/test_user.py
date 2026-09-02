"""Comprehensive tests for the User entity end-to-end."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.crud.user import UserCRUD
from src.models.categories.sqlmodels.user import UserCreate


@pytest.mark.asyncio
async def test_create_user_success(client: AsyncClient):
    """Creating a user returns HTTP 200 with the created entity.

    Every endpoint in this project answers 200; see the Layers section of
    the README.
    """
    payload = {
        "username": "johndoe",
        "email": "johndoe@example.com",
        "full_name": "John Doe",
        "is_active": True,
        "password": "test-password-123",
    }
    response = await client.post("/user/", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["username"] == "johndoe"
    assert data["email"] == "johndoe@example.com"
    assert data["full_name"] == "John Doe"
    assert data["is_active"] is True
    assert "id" in data
    assert "created_at" in data


@pytest.mark.asyncio
async def test_create_user_case_insensitive_username_conflict(client: AsyncClient):
    """Creating 'TestUser' and then 'testuser' must result in a 409 Conflict."""
    payload1 = {
        "username": "TestUser",
        "email": "testuser1@example.com",
        "full_name": "Test User",
        "password": "test-password-123",
    }
    response1 = await client.post("/user/", json=payload1)
    assert response1.status_code == 200

    payload2 = {
        "username": "testuser",  # Same username in lowercase
        "email": "testuser2@example.com",
        "full_name": "Test User Duplicate",
        "password": "test-password-123",
    }
    response2 = await client.post("/user/", json=payload2)
    assert response2.status_code == 409
    assert response2.json()["detail"] == "username-already-exists"


@pytest.mark.asyncio
async def test_create_user_case_insensitive_email_conflict(client: AsyncClient):
    """Creating 'user@example.com' and then 'USER@EXAMPLE.COM' must result in a 409 Conflict."""
    payload1 = {
        "username": "emailtest1",
        "email": "User@Example.COM",
        "full_name": "Email User 1",
        "password": "test-password-123",
    }
    response1 = await client.post("/user/", json=payload1)
    assert response1.status_code == 200

    payload2 = {
        "username": "emailtest2",
        "email": "user@example.com",  # Same email in lowercase
        "full_name": "Email User 2",
        "password": "test-password-123",
    }
    response2 = await client.post("/user/", json=payload2)
    assert response2.status_code == 409
    assert response2.json()["detail"] == "email-already-exists"


@pytest.mark.asyncio
async def test_read_user_by_id_and_not_found(admin_client: AsyncClient):
    """Reading a user by ID returns 200, unknown ID returns 404."""
    payload = {
        "username": "readuser",
        "email": "readuser@example.com",
        "full_name": "Read User",
        "password": "test-password-123",
    }
    create_res = await admin_client.post("/user/", json=payload)
    assert create_res.status_code == 200
    user_id = create_res.json()["id"]

    # Read existing
    get_res = await admin_client.get(f"/user/{user_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == user_id
    assert get_res.json()["username"] == "readuser"

    # Read non-existent
    unknown_res = await admin_client.get("/user/non-existent-user-id-12345")
    assert unknown_res.status_code == 404
    assert unknown_res.json()["detail"] == "user-not-found"


@pytest.mark.asyncio
async def test_read_users_pagination(admin_client: AsyncClient):
    """Paging through users respects skip and limit, and returns UsersResponse."""
    # List users
    response = await admin_client.get("/user/?skip=0&limit=10")
    assert response.status_code == 200
    data = response.json()
    assert "total" in data
    assert "users" in data
    assert isinstance(data["users"], list)

    # Invalid pagination parameters must return 422
    invalid_skip = await admin_client.get("/user/?skip=-1&limit=10")
    assert invalid_skip.status_code == 422

    invalid_limit = await admin_client.get("/user/?skip=0&limit=0")
    assert invalid_limit.status_code == 422


@pytest.mark.asyncio
async def test_partial_update_user(admin_client: AsyncClient):
    """PATCH updates only provided fields and leaves omitted fields unchanged."""
    create_res = await admin_client.post(
        "/user/",
        json={
            "username": "patchuser",
            "email": "patchuser@example.com",
            "full_name": "Original Name",
            "is_active": True,
            "password": "test-password-123",
        },
    )
    assert create_res.status_code == 200
    user_id = create_res.json()["id"]

    # Partial update: only full_name
    patch_res = await admin_client.patch(
        f"/user/{user_id}",
        json={"full_name": "Updated Name"},
    )
    assert patch_res.status_code == 200
    updated_data = patch_res.json()
    assert updated_data["full_name"] == "Updated Name"
    assert updated_data["username"] == "patchuser"
    assert updated_data["email"] == "patchuser@example.com"
    assert updated_data["is_active"] is True

    # 404 on unknown ID
    unknown_patch = await admin_client.patch(
        "/user/non-existent-id",
        json={"full_name": "Ghost"},
    )
    assert unknown_patch.status_code == 404


@pytest.mark.asyncio
async def test_delete_user_and_soft_delete(admin_client: AsyncClient):
    """Deleting a user returns 200 with a message; later reads and deletes 404."""
    create_res = await admin_client.post(
        "/user/",
        json={
            "username": "deleteuser",
            "email": "deleteuser@example.com",
            "full_name": "Delete Me",
            "password": "test-password-123",
        },
    )
    assert create_res.status_code == 200
    user_id = create_res.json()["id"]

    # Delete existing user -> 200 with an i18n message key
    delete_res = await admin_client.delete(f"/user/{user_id}")
    assert delete_res.status_code == 200
    assert delete_res.json()["message"] == "user-deleted"

    # Subsequent GET -> 404
    get_res = await admin_client.get(f"/user/{user_id}")
    assert get_res.status_code == 404

    # Subsequent DELETE -> 404
    delete_again_res = await admin_client.delete(f"/user/{user_id}")
    assert delete_again_res.status_code == 404


@pytest.mark.asyncio
async def test_invalid_input_validation(client: AsyncClient):
    """Invalid input (short username, invalid email format) returns 422."""
    # Username too short (< 3 chars)
    short_username_res = await client.post(
        "/user/",
        json={
            "username": "ab",
            "email": "valid@example.com",
            "full_name": "Short Name",
            "password": "test-password-123",
        },
    )
    assert short_username_res.status_code == 422

    # Invalid email format
    invalid_email_res = await client.post(
        "/user/",
        json={
            "username": "validname",
            "email": "not-an-email",
            "full_name": "Valid Name",
            "password": "test-password-123",
        },
    )
    assert invalid_email_res.status_code == 422


@pytest.mark.asyncio
async def test_crud_unique_field_lookups(db_session: AsyncSession):
    """CRUD helper functions read_user_by_username and read_user_by_email work correctly."""
    user_in = UserCreate(
        username="cruduniqueuser",
        email="crudunique@example.com",
        full_name="CRUD Unique User",
        password="test-password-123",
    )
    created = await UserCRUD.create_user(user_in, db_session)
    assert created.id is not None

    # Lookup by username
    by_username = await UserCRUD.read_user_by_username("cruduniqueuser", db_session)
    assert by_username is not None
    assert by_username.id == created.id
    assert by_username.email == "crudunique@example.com"

    # Lookup by email
    by_email = await UserCRUD.read_user_by_email("crudunique@example.com", db_session)
    assert by_email is not None
    assert by_email.id == created.id
    assert by_email.username == "cruduniqueuser"

    # Non-existent lookups return None
    assert await UserCRUD.read_user_by_username("nonexistent", db_session) is None
    assert (
        await UserCRUD.read_user_by_email("nonexistent@example.com", db_session) is None
    )
