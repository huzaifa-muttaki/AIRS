"""
Mirrors `src/types/common.ts` exactly. Read directly from the frontend
source (not guessed) before writing this file.
"""

from typing import Literal

from app.schemas.base import CamelModel

RiskLevel = Literal["Low", "Medium", "High", "Critical"]
Severity = Literal["critical", "high", "medium", "low"]
Effort = Literal["Small", "Medium", "Large"]
ValidationVerdict = Literal[
    "Production Ready", "Ready for Staging", "Needs Improvement", "Not Ready", "Insufficient Evidence"
]


class RecommendationOut(CamelModel):
    id: str
    title: str
    description: str
    severity: Severity
    category: str
    effort: Effort
    # Concrete evidence linkage — which tool raised it, its rule id, and
    # the file/line it points at. Null when the finding isn't tied to a
    # specific location (e.g. a runtime crash, a dependency CVE).
    source: str | None = None
    rule_id: str | None = None
    file_path: str | None = None
    line_number: int | None = None
    column_number: int | None = None
    reference_url: str | None = None
    # The analyzer's own severity label, verbatim (CVSS vector, "MODERATE", …).
    raw_severity: str | None = None


class TimeSeriesPointOut(CamelModel):
    time: str
    cpu: float
    memory: float
    response_time: float
    requests: int


class TrendPointOut(CamelModel):
    date: str
    readiness: float
    security: float
    stability: float
