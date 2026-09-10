"""Email templates for citizen notifications.

All copy is in Turkish and structured as reusable pure functions. In accordance
with privacy requirements, emails carry no passwords, authentication tokens,
or personal data beyond the request tracking code and status information.
"""

from typing import Optional, Tuple


def render_request_created_email(
    tracking_code: str, municipality_name: str
) -> Tuple[str, str]:
    """Subject and body for an acknowledged request."""
    subject = f"[{municipality_name}] Talebiniz Alındı (Takip No: {tracking_code})"
    body = (
        "Sayın Vatandaşımız,\n"
        "\n"
        "İletmiş olduğunuz talep başarıyla kayıt altına alınmıştır.\n"
        "\n"
        f"Takip Kodunuz: {tracking_code}\n"
        "\n"
        "ÖNEMLİ BİLGİLENDİRME:\n"
        "Talebinizin durumunu sorgulamak ve işlem sürecini takip edebilmek için "
        "bu takip koduna ihtiyacınız olacaktır. Lütfen takip kodunuzu kaydetmeyi "
        "unutmayınız; talebinize erişmenin tek yolu bu koddur.\n"
        "\n"
        "Talebiniz ilgili belediye birimimize sevk edildiğinde ve durumunda bir "
        "gelişme olduğunda tarafınıza e-posta ile bilgilendirme yapılacaktır.\n"
        "\n"
        "İyi günler dileriz.\n"
        f"{municipality_name}\n"
    )
    return subject, body


def render_department_assigned_email(
    tracking_code: str, department_name: str, municipality_name: str
) -> Tuple[str, str]:
    """Subject and body when a request is routed to a municipal unit."""
    subject = (
        f"[{municipality_name}] Talebiniz İlgili Birime Sevk Edildi "
        f"(Takip No: {tracking_code})"
    )
    body = (
        "Sayın Vatandaşımız,\n"
        "\n"
        f"{tracking_code} takip numaralı talebiniz incelenmiş ve gereği için "
        f'"{department_name}" birimimize sevk edilmiştir.\n'
        "\n"
        "Talebinizin işlem süreci ilgili birimimiz tarafından başlatılmıştır. "
        "Takip kodunuz ile sistemimiz üzerinden güncel durumu inceleyebilirsiniz.\n"
        "\n"
        "İyi günler dileriz.\n"
        f"{municipality_name}\n"
    )
    return subject, body


def render_resolution_status_email(
    tracking_code: str,
    is_resolved: bool,
    resolution_description: Optional[str],
    municipality_name: str,
) -> Tuple[str, str]:
    """Subject and body when a request reaches a terminal status (resolved or closed)."""
    if is_resolved:
        subject = f"[{municipality_name}] Talebiniz Çözüldü (Takip No: {tracking_code})"
        desc_text = (
            f"\nÇözüm Açıklaması:\n{resolution_description}\n"
            if resolution_description
            else ""
        )
        body = (
            "Sayın Vatandaşımız,\n"
            "\n"
            f"{tracking_code} takip numaralı talebiniz çözüme kavuşturulmuştur.\n"
            f"{desc_text}\n"
            "Detayları takip kodunuz ile sistemimiz üzerinden görüntüleyebilirsiniz.\n"
            "\n"
            "İyi günler dileriz.\n"
            f"{municipality_name}\n"
        )
    else:
        subject = (
            f"[{municipality_name}] Talebiniz Sonuçlandı (Takip No: {tracking_code})"
        )
        desc_text = (
            f"\nAçıklama:\n{resolution_description}\n" if resolution_description else ""
        )
        body = (
            "Sayın Vatandaşımız,\n"
            "\n"
            f"{tracking_code} takip numaralı talebiniz incelenmiş ve sonuçlandırılmıştır.\n"
            f"{desc_text}\n"
            "Detayları takip kodunuz ile sistemimiz üzerinden inceleyebilirsiniz.\n"
            "\n"
            "İyi günler dileriz.\n"
            f"{municipality_name}\n"
        )
    return subject, body
