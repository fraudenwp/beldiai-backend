"""Which SLA policy applies to a request.

Pure matching, no database access, so the three callers that need it --
SlaPolicyCRUD.resolve_policy_for_request, SlaService and the SLA cron -- share
one implementation instead of the three copies this started as.

Most specific wins: department + category, then category alone, then
department alone, then a global fallback (both null). Candidates within one
level are ordered by id, so a request always resolves to the same policy even
when two policies share a scope, rather than whichever row the database
happened to return first.
"""

from typing import Callable, Optional, Sequence, TypeVar

# Any policy-shaped row: the SlaPolicy table model or its response schema.
PolicyT = TypeVar("PolicyT")


def _first(
    policies: Sequence[PolicyT], matches: Callable[[PolicyT], bool]
) -> Optional[PolicyT]:
    for policy in policies:
        if matches(policy):
            return policy
    return None


def match_policy(
    department_id: Optional[str],
    request_category_id: Optional[str],
    policies: Sequence[PolicyT],
) -> Optional[PolicyT]:
    """The most specific policy covering this department/category pair."""
    ordered = sorted(policies, key=lambda policy: policy.id)

    if department_id and request_category_id:
        exact = _first(
            ordered,
            lambda p: (
                p.department_id == department_id
                and p.request_category_id == request_category_id
            ),
        )
        if exact is not None:
            return exact

    if request_category_id:
        by_category = _first(
            ordered,
            lambda p: (
                p.request_category_id == request_category_id and p.department_id is None
            ),
        )
        if by_category is not None:
            return by_category

    if department_id:
        by_department = _first(
            ordered,
            lambda p: (
                p.department_id == department_id and p.request_category_id is None
            ),
        )
        if by_department is not None:
            return by_department

    return _first(
        ordered,
        lambda p: p.department_id is None and p.request_category_id is None,
    )
