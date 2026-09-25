from enum import Enum


class RequestSortField(str, Enum):
    """Columns the operator panel is allowed to sort the request list by.

    A small, explicit allow-list rather than accepting any column name --
    sorting by an arbitrary field (e.g. description) would be slow with no
    index and isn't something the panel needs.
    """

    CREATED_AT = "created_at"
    PRIORITY_SCORE = "priority_score"
