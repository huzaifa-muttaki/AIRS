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
