"""Aggregate router: mounts every controller onto the application."""

from fastapi import APIRouter

from src.controllers import (
    administrator,
    auth,
    department,
    department_staff,
    incident,
    petition,
    report,
    request,
    request_category,
    request_file,
    request_type,
    sla_policy,
    user,
)

api_router = APIRouter()
api_router.include_router(administrator.router)
api_router.include_router(auth.router)
api_router.include_router(department.router)
api_router.include_router(department_staff.router)
api_router.include_router(incident.router)
api_router.include_router(petition.router)
api_router.include_router(report.router)
api_router.include_router(request.router)
api_router.include_router(request_category.router)
api_router.include_router(request_file.router)
api_router.include_router(request_file.request_file_router)
api_router.include_router(request_type.router)
api_router.include_router(sla_policy.router)
api_router.include_router(user.router)
