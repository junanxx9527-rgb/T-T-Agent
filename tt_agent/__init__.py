"""T-T Agent academic document formatting engine."""

from .engine import DocxFormatEngine
from .agent import AcademicFormatAgent
from .models import AuditReport, FormatRulePack
from .requirements import RequirementCompiler

__all__ = [
    "AcademicFormatAgent",
    "AuditReport",
    "DocxFormatEngine",
    "FormatRulePack",
    "RequirementCompiler",
]
__version__ = "0.1.0"
