from enum import Enum


class IncidentLinkAction(str, Enum):
    """Bir talep-olay ilişkisinde geçmişe yazılan olayın türü.

    SUGGESTED, PR 2'de aday tespiti tarafından yazılacak (henüz PR 1'de
    üretilmiyor, ama migration'ı ileriye taşımamak için enum'a şimdiden
    ekleniyor -- issue'nun "reddedilen aday tekrar önerilmiyor" kısıtı,
    ret kaydının aynı tabloda sorgulanmasını gerektiriyor).
    """

    SUGGESTED = "önerildi"
    LINKED = "bağlandı"
    REJECTED = "reddedildi"
    UNLINKED = "ayrıldı"
