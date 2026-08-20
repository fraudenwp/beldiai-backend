from enum import Enum


class ResolutionStatus(str, Enum):
    ONGOING = "devam ediyor"
    RESOLVED = "çözüldü"
    UNRESOLVED = "çözülemedi"
