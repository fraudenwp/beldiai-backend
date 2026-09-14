"""Timestamps leave the API labelled as UTC, so clients in any timezone read
the same instant (see src/utils/timestamps.py)."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase
from src.utils.timestamps import TURKEY_TIMEZONE


def test_naive_stored_timestamp_is_labelled_utc():
    """Columns hold naive UTC; the wall-clock value is kept, only the label is
    added -- shifting it would move every timestamp by the server's offset."""
    stored = datetime(2026, 9, 14, 9, 28, 6)  # noqa: DTZ001 -- naive is the stored form
    body = ResponseBase(id="x", created_at=stored).model_dump_json()
    assert '"created_at":"2026-09-14T09:28:06Z"' in body


def test_aware_timestamp_is_converted_to_utc():
    local = datetime(2026, 9, 14, 12, 28, 6, tzinfo=TURKEY_TIMEZONE)
    body = ResponseBase(id="x", created_at=local, updated_at=local).model_dump_json()
    assert '"created_at":"2026-09-14T09:28:06Z"' in body
    assert '"updated_at":"2026-09-14T09:28:06Z"' in body


@pytest.mark.asyncio
async def test_api_returns_current_utc_instant_for_new_request(client: AsyncClient):
    """A request filed now comes back stamped with the current UTC instant, so
    a browser converting it to local time shows the real filing time instead
    of one three hours early."""
    response = await client.post(
        "/request/",
        json={"description": "Saat testi", "guest_name": "Test Vatandaş"},
    )
    assert response.status_code == 200

    created_at = response.json()["created_at"]
    assert created_at.endswith("Z")
    assert abs(datetime.now(timezone.utc) - datetime.fromisoformat(created_at)) < (
        timedelta(minutes=1)
    )
