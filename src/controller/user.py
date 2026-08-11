"""User endpoints. Kept thin: each route delegates straight to the crud layer."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.crud import user as user_crud
from src.database import get_db
from src.models.basemodels.user import UserCreate, UserRead, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserRead])
async def get_multiple(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    return await user_crud.get_multiple(db, skip=skip, limit=limit)


@router.get("/{user_id}", response_model=UserRead)
async def get(user_id: int, db: AsyncSession = Depends(get_db)):
    user = await user_crud.get(db, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")
    return user


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create(data: UserCreate, db: AsyncSession = Depends(get_db)):
    if await user_crud.get_by_username(db, data.username) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already taken")
    if await user_crud.get_by_email(db, data.email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    return await user_crud.create(db, data)


@router.patch("/{user_id}", response_model=UserRead)
async def update(user_id: int, data: UserUpdate, db: AsyncSession = Depends(get_db)):
    user = await user_crud.get(db, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")
    return await user_crud.update(db, user, data)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(user_id: int, db: AsyncSession = Depends(get_db)):
    user = await user_crud.get(db, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")
    await user_crud.delete(db, user)
