# coordinator/models.py
from pydantic import BaseModel
from typing import Dict, Any, List

class AnswerRequest(BaseModel):
    question: str

class UpstreamResult(BaseModel):
    service: str
    status: str
    response: Dict[str, Any] | None = None
    error: str | None = None
    latency_ms: float

class AnswerResponse(BaseModel):
    results: Dict[str, Any]
    partial: bool
    responded: List[str]
    total_latency_ms: float
    timestamp: str