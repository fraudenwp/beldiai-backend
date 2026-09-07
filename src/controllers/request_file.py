"""RequestFile endpoints. Kept thin: each route delegates straight to the crud
layer.

Two routers: `router` nests file operations under a request
(/request/{request_id}/files, /request/tracking/{tracking_code}/files);
`request_file_router` addresses a single file directly by its own id
(/request_file/{request_file_id}), which doesn't fit the /request prefix.
"""

from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.env import UPLOAD_DIR
from src.crud.request import RequestCRUD
from src.crud.request_file import RequestFileCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.request_file import (
    RequestFileResponse,
)
from src.models.categories.basemodels.response.base import MessageResponse
from src.utils.current_user import CurrentUser, get_current_user

router = APIRouter(prefix="/request", tags=["request_file"])
request_file_router = APIRouter(prefix="/request_file", tags=["request_file"])


class RequestFileController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.post(
        "/{request_id}/files",
        response_model=RequestFileResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_request_file(
        request_id: str,
        upload: UploadFile = File(...),
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        original_filename = (upload.filename or "upload")[:255]
        request_file = await RequestFileCRUD.create_request_file(
            request_id, upload, original_filename, db, current_user
        )
        if request_file is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return request_file

    @staticmethod
    @router.post(
        "/tracking/{tracking_code}/files",
        response_model=RequestFileResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_request_file_by_tracking_code(
        tracking_code: str,
        upload: UploadFile = File(...),
        db: AsyncSession = Depends(get_session),
    ):
        """Guest upload: no account needed, just the code they were given."""
        request = await RequestCRUD.read_request_by_tracking_code(tracking_code, db)
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")

        original_filename = (upload.filename or "upload")[:255]
        request_file = await RequestFileCRUD.create_request_file(
            request.id, upload, original_filename, db, current_user=None
        )
        if request_file is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return request_file

    @staticmethod
    @router.get(
        "/{request_id}/files",
        response_model=List[RequestFileResponse],
        status_code=status.HTTP_200_OK,
    )
    async def read_request_files(
        request_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestFileCRUD.read_request_files(request_id, db, current_user)

    @staticmethod
    @router.get(
        "/tracking/{tracking_code}/files",
        response_model=List[RequestFileResponse],
        status_code=status.HTTP_200_OK,
    )
    async def read_request_files_by_tracking_code(
        tracking_code: str,
        db: AsyncSession = Depends(get_session),
    ):
        """Guest-facing lookup: no account needed, just the code they were given."""
        request = await RequestCRUD.read_request_by_tracking_code(tracking_code, db)
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return await RequestFileCRUD.read_request_files(
            request.id, db, current_user=None
        )

    @staticmethod
    @router.get(
        "/tracking/{tracking_code}/files/{request_file_id}/download",
        status_code=status.HTTP_200_OK,
    )
    async def download_request_file_by_tracking_code(
        tracking_code: str,
        request_file_id: str,
        db: AsyncSession = Depends(get_session),
    ):
        """Guest download: no account needed, just the code they were given.

        The file must belong to the request tracking_code resolves to --
        otherwise holding one code would let a guest fetch any file by id.
        """
        request = await RequestCRUD.read_request_by_tracking_code(tracking_code, db)
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")

        request_file = await RequestFileCRUD.read_request_file(
            request_file_id, db, current_user=None
        )
        if request_file is None or request_file.request_id != request.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requestfile-not-found")

        return FileResponse(
            Path(UPLOAD_DIR) / request_file.file_path,
            filename=request_file.original_filename,
        )

    @staticmethod
    @request_file_router.get(
        "/{request_file_id}/download",
        status_code=status.HTTP_200_OK,
    )
    async def download_request_file(
        request_file_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        request_file = await RequestFileCRUD.read_request_file(
            request_file_id, db, current_user
        )
        if request_file is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requestfile-not-found")
        return FileResponse(
            Path(UPLOAD_DIR) / request_file.file_path,
            filename=request_file.original_filename,
        )

    @staticmethod
    @request_file_router.delete(
        "/{request_file_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_request_file(
        request_file_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        if not await RequestFileCRUD.delete_request_file(
            request_file_id, db, current_user
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requestfile-not-found")
        return MessageResponse(message="requestfile-deleted")
