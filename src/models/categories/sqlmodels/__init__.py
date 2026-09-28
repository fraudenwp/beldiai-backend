"""Table models.

Importing this package registers every model with `SQLModel.metadata` and the
SQLAlchemy class registry. Both are required before mappers configure, because
relationships reference their target by class name — so import this package
(not individual modules) from the app entrypoint and from the Alembic env.
"""

from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.base import TableBase
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.incident import Incident
from src.models.categories.sqlmodels.incident_link_history import IncidentLinkHistory
from src.models.categories.sqlmodels.petition import Petition
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_classification_history import (
    RequestClassificationHistory,
)
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)
from src.models.categories.sqlmodels.request_file import RequestFile
from src.models.categories.sqlmodels.request_notification import RequestNotification
from src.models.categories.sqlmodels.request_priority_history import (
    RequestPriorityHistory,
)
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)
from src.models.categories.sqlmodels.request_review_status_history import (
    RequestReviewStatusHistory,
)
from src.models.categories.sqlmodels.request_type import RequestType
from src.models.categories.sqlmodels.sla_policy import SlaPolicy
from src.models.categories.sqlmodels.user import User

__all__ = [
    "Administrator",
    "Department",
    "DepartmentStaff",
    "Incident",
    "IncidentLinkHistory",
    "Petition",
    "Request",
    "RequestCategory",
    "RequestClassificationHistory",
    "RequestDepartmentAssignmentHistory",
    "RequestFile",
    "RequestNotification",
    "RequestPriorityHistory",
    "RequestResolutionStatusHistory",
    "RequestReviewStatusHistory",
    "RequestType",
    "SlaPolicy",
    "TableBase",
    "User",
]
