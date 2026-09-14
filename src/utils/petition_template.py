"""Renders the formal petition text generated from a request.

The format follows the structure requested for this system: a salutation,
a subject, a body, the closing phrase, a date, and the applicant's
identifying details.

Kanun No. 3071 (Dilekçe Hakkının Kullanılmasına Dair Kanun), Madde 4, requires
three things of a written petition: name-surname, a signature, and a work or
residence address. This system collects neither a citizen's nor a guest's
address, so `_PLACEHOLDER` stands in for it rather than fabricating one; a
signature line is omitted entirely, since this renders plain text only (no
PDF/e-signature output is in scope) and a placeholder line would only look
like the system captured something it did not.
"""

from src.constants.env import BELEDIYE_ADI
from src.models.categories.sqlmodels.request import Request
from src.utils.timestamps import turkey_today

_PLACEHOLDER = "[Belirtilmemiş]"


def render_petition_text(request: Request) -> str:
    """Pure function: no I/O, so a Request built entirely in memory is enough
    to unit test it -- no db_session needed.

    `request.user` must already be loaded (selectinload) by the caller;
    request_type/request_category/department are lazy="selectin" on Request
    itself and need no such care.
    """
    applicant_name = (
        request.user.full_name if request.user else request.guest_name
    ) or _PLACEHOLDER

    subject = (
        " - ".join(
            name
            for name in (
                request.request_category.name if request.request_category else None,
                request.request_type.name if request.request_type else None,
            )
            if name
        )
        or "Genel"
    )

    department_name = request.department.name if request.department else _PLACEHOLDER

    return (
        f"{BELEDIYE_ADI} BAŞKANLIĞINA\n"
        "\n"
        f"Konu: {subject} (Talep No: {request.tracking_code})\n"
        f"İlgili Birim: {department_name}\n"
        "\n"
        f"{applicant_name} tarafından iletilen talep:\n"
        "\n"
        f"    {request.description}\n"
        "\n"
        "Gereğini bilgilerinize arz ederim.\n"
        "\n"
        f"Tarih: {turkey_today().strftime('%d.%m.%Y')}\n"
        f"Ad Soyad: {applicant_name}\n"
        f"Adres: {_PLACEHOLDER}\n"
        f"Telefon: {_PLACEHOLDER}\n"
    )
