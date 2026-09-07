"""Data access layer: async database operations for the request_file table,
plus the streaming disk-write helper for the raw upload it wraps.
"""

from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import filetype
from fastapi import HTTPException, UploadFile
from sqlalchemy import and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import insert, select, update
from starlette import status
from starlette.concurrency import run_in_threadpool

from src.constants.env import ALLOWED_FILE_TYPES, MAX_FILE_SIZE_MB, UPLOAD_DIR
from src.crud.request import RequestCRUD
from src.models.categories.basemodels.for_sqlmodels.request_file import (
    RequestFileResponse,
)
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_file import RequestFile, RequestFileCreate
from src.utils.current_user import CurrentUser
from src.utils.identifier import uuid7_str

_CHUNK_SIZE = 8 * 1024
# The sniff window filetype.guess() gets before we give up and wait for EOF.
# Not every allowed type needs this many bytes -- PNG's whole magic number is
# 8 bytes -- so a shorter buffer is still worth guessing at, never assumed
# invalid just for being short.
_SNIFF_BYTES = 261
_MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024


async def _try_sniff_and_open(upload_dir: Path, sniff_buffer: bytes):
    """Guess `sniff_buffer`'s real type, and if it's allowed, open a fresh
    UPLOAD_DIR file named for that type and write the buffer to it.

    Returns (handle, destination_path, kind). Raises file-type-not-allowed
    if filetype can't identify the buffer, or identifies something not in
    ALLOWED_FILE_TYPES -- including when the buffer is shorter than
    _SNIFF_BYTES, since filetype.guess() only needs as many bytes as the
    matched type's own magic number, not the full sniff window.
    """
    kind = filetype.guess(sniff_buffer)
    if kind is None or kind.mime not in ALLOWED_FILE_TYPES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "file-type-not-allowed"
        )

    generated_filename = f"{uuid7_str()}.{kind.extension}"
    destination_path = upload_dir / generated_filename
    await run_in_threadpool(upload_dir.mkdir, parents=True, exist_ok=True)
    handle = await run_in_threadpool(destination_path.open, "wb")
    await run_in_threadpool(handle.write, sniff_buffer)
    return handle, destination_path, kind


async def _save_upload(upload: UploadFile) -> Tuple[str, str]:
    """Stream `upload` to UPLOAD_DIR, verifying its real content type and size
    as it goes, and return (generated_filename, mime_type).

    Content-Type and the filename the client sent are never trusted: the type
    is sniffed from the file's own magic bytes, and the name on disk is a
    fresh uuid7 plus the extension that sniff implies -- so a client can
    neither choose where its upload lands nor claim to be something it isn't.

    `upload.size` reflects what the multipart parser has already written for
    this part, so a declared size over the limit is rejected before this
    function reads a single chunk. That alone isn't enough -- a client can
    omit or lie about it -- so the read loop re-checks a running total once
    the type is known, and unlinks whatever was written so far if it is
    crossed mid-stream.
    """
    if upload.size is not None and upload.size > _MAX_FILE_SIZE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file-too-large")

    upload_dir = Path(UPLOAD_DIR)
    sniff_buffer = b""
    kind = None
    destination_path: Optional[Path] = None
    handle = None
    total_written = 0

    try:
        while True:
            chunk = await upload.read(_CHUNK_SIZE)
            if not chunk:
                break

            if handle is None:
                sniff_buffer += chunk
                if len(sniff_buffer) < _SNIFF_BYTES:
                    continue

                handle, destination_path, kind = await _try_sniff_and_open(
                    upload_dir, sniff_buffer
                )
                total_written = len(sniff_buffer)
                continue

            total_written += len(chunk)
            if total_written > _MAX_FILE_SIZE_BYTES:
                raise HTTPException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file-too-large"
                )
            await run_in_threadpool(handle.write, chunk)

        if handle is None:
            # EOF before a full sniff window accumulated -- try anyway with
            # whatever was buffered, rather than assuming the file is
            # invalid just for being short.
            handle, destination_path, kind = await _try_sniff_and_open(
                upload_dir, sniff_buffer
            )

        return destination_path.name, kind.mime
    except HTTPException:
        if handle is not None:
            await run_in_threadpool(handle.close)
            handle = None
        if destination_path is not None:
            destination_path.unlink(missing_ok=True)
        raise
    finally:
        if handle is not None:
            await run_in_threadpool(handle.close)


class RequestFileCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at.

    A file's visibility is exactly the visibility of the request it is
    attached to -- there is no separate ownership concept for files.
    """

    @staticmethod
    async def _visible_conditions(current_user: CurrentUser, db: AsyncSession) -> list:
        return await RequestCRUD._visibility_conditions(current_user, db)

    @staticmethod
    async def create_request_file(
        request_id: str,
        upload: UploadFile,
        original_filename: str,
        db: AsyncSession,
        current_user: Optional[CurrentUser],
    ) -> Optional[RequestFileResponse]:
        """Attach an upload to a request.

        Existence and visibility are checked before a single byte is written
        to disk: an out-of-scope or missing request_id must not leave an
        orphaned file behind. A guest (current_user is None) only gets an
        existence check -- tracking-code access has no scope to enforce.

        No IntegrityError handling is needed here the way RequestCRUD has it
        for foreign-key violations: existence is checked above before any
        write, and the project never physically deletes rows (see README's
        soft-delete convention), so the referenced request_id cannot
        disappear between the check and the insert.
        """
        if current_user is None:
            visible = await RequestCRUD.request_exists(request_id, db)
        else:
            visible = (
                await RequestCRUD.read_request(request_id, db, current_user) is not None
            )
        if not visible:
            return None

        generated_filename, mime_type = await _save_upload(upload)

        payload = RequestFileCreate(
            request_id=request_id,
            file_type=mime_type,
            file_path=generated_filename,
            original_filename=original_filename,
        ).model_dump()
        result = await db.execute(
            insert(RequestFile).values(**payload).returning(RequestFile)
        )
        row = result.scalars().one()
        await db.commit()
        return RequestFileResponse.model_validate(row)

    @staticmethod
    async def read_request_files(
        request_id: str, db: AsyncSession, current_user: Optional[CurrentUser]
    ) -> List[RequestFileResponse]:
        """List a request's files. A guest (current_user is None) reaches this
        only via the tracking-code lookup, which has already proven they hold
        the code -- no further scoping applies here.
        """
        conditions = [
            RequestFile.request_id == request_id,
            RequestFile.deleted_at.is_(None),
        ]
        if current_user is None:
            result = await db.execute(select(RequestFile).where(and_(*conditions)))
        else:
            conditions.append(Request.deleted_at.is_(None))
            conditions += await RequestFileCRUD._visible_conditions(current_user, db)
            result = await db.execute(
                select(RequestFile)
                .join(Request, RequestFile.request_id == Request.id)
                .where(and_(*conditions))
            )
        return [RequestFileResponse.model_validate(row) for row in result.scalars()]

    @staticmethod
    async def read_request_file(
        request_file_id: str, db: AsyncSession, current_user: Optional[CurrentUser]
    ) -> Optional[RequestFileResponse]:
        """A guest (current_user is None) reaches this only via the
        tracking-code lookup, which has already proven they hold the code --
        no further scoping applies here.
        """
        conditions = [
            RequestFile.id == request_file_id,
            RequestFile.deleted_at.is_(None),
            Request.deleted_at.is_(None),
        ]
        if current_user is not None:
            conditions += await RequestFileCRUD._visible_conditions(current_user, db)
        result = await db.execute(
            select(RequestFile)
            .join(Request, RequestFile.request_id == Request.id)
            .where(and_(*conditions))
        )
        row = result.scalars().one_or_none()
        return RequestFileResponse.model_validate(row) if row else None

    @staticmethod
    async def delete_request_file(
        request_file_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> bool:
        """Soft delete. The file on disk is left in place -- a physical delete
        here would race a concurrent read serving the same path, and disk
        space for a soft-deleted upload is cheap next to that risk.
        """
        visible_conditions = await RequestFileCRUD._visible_conditions(current_user, db)
        visible_request_ids = select(Request.id).where(
            Request.id == RequestFile.request_id,
            Request.deleted_at.is_(None),
            *visible_conditions,
        )

        result = await db.execute(
            update(RequestFile)
            .where(
                RequestFile.id == request_file_id,
                RequestFile.deleted_at.is_(None),
                RequestFile.request_id.in_(visible_request_ids),
            )
            .values(deleted_at=datetime.now())
            .returning(RequestFile.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
