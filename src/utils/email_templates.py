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


def render_sla_warning_email(
    tracking_code: str,
    department_name: str,
    target_hours: int,
    municipality_name: str,
    remaining_seconds: Optional[int] = None,
) -> Tuple[str, str]:
    """Subject and body for a warning that a request is approaching its SLA deadline."""
    subject = (
        f"[{municipality_name}] [SLA Uyarısı] {tracking_code} Takip Nolu "
        "Talep Hedef Süresine Yaklaşıyor"
    )
    remaining_text = ""
    if remaining_seconds is not None and remaining_seconds > 0:
        rem_hours = remaining_seconds / 3600.0
        remaining_text = f"Kalan Yaklaşık Süre: {rem_hours:.1f} saat\n"

    body = (
        "Sayın İlgili,\n"
        "\n"
        f"{tracking_code} takip numaralı talep için belirlenen {target_hours} saatlik "
        "çözüm süresi hedefinin uyarı eşiğine ulaşılmıştır.\n"
        "\n"
        f"İlgili Birim: {department_name}\n"
        f"Hedef Yanıt Süresi: {target_hours} saat\n"
        f"{remaining_text}\n"
        "Talebin hedef süresi aşılmadan önce ivedilikle incelenmesi ve "
        "işlemlerin tamamlanması rica olunur.\n"
        "\n"
        "İyi çalışmalar dileriz.\n"
        f"{municipality_name} - SLA Takip Sistemi\n"
    )
    return subject, body


def render_sla_breach_email(
    tracking_code: str,
    department_name: str,
    target_hours: int,
    municipality_name: str,
    breached_by_seconds: Optional[int] = None,
    is_admin: bool = False,
) -> Tuple[str, str]:
    """Subject and body when a request has breached its SLA response target."""
    role_prefix = "[YÖNETİCİ BİLGİLENDİRME] " if is_admin else ""
    subject = (
        f"[{municipality_name}] [SLA İhlali] {role_prefix}{tracking_code} Takip Nolu "
        "Talep Hedef Süresini Aştı"
    )
    overdue_text = ""
    if breached_by_seconds is not None and breached_by_seconds > 0:
        over_hours = breached_by_seconds / 3600.0
        overdue_text = f"Hedef Aşım Süresi: Yaklaşık {over_hours:.1f} saat gecikmede\n"

    escalation_note = (
        "NOT: Bu bildirim, hedef süresi aşılmış talep için amir/yönetici "
        "eskalasyonu kapsamında tarafınıza iletilmiştir.\n\n"
        if is_admin
        else ""
    )

    body = (
        "Sayın Yetkili,\n"
        "\n"
        f"{tracking_code} takip numaralı talep için tanımlanan {target_hours} saatlik "
        "yanıt süresi hedefi aşılmıştır (SLA İhlali).\n"
        "\n"
        f"İlgili Birim: {department_name}\n"
        f"Hedef Süre: {target_hours} saat\n"
        f"{overdue_text}\n"
        f"{escalation_note}"
        "Gecikmede olan talebin durumunu sistem üzerinden ivedilikle inceleyiniz ve "
        "sonuçlandırılmasını sağlayınız.\n"
        "\n"
        "İyi çalışmalar dileriz.\n"
        f"{municipality_name} - SLA Takip Sistemi\n"
    )
    return subject, body
