from enum import Enum


class ReviewStatus(str, Enum):
    PENDING = "onay bekliyor"
    APPROVED = "onaylandı"
    REJECTED = "onaylanmadı"
