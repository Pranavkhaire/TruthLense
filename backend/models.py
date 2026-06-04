"""Typed payload helpers for TruthLens responses."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List


@dataclass
class EvidenceItem:
    source: str
    url: str
    text: str
    title: str = ""
    similarity: float = 0.0
    keyword_overlap: float = 0.0

    def to_dict(self) -> Dict[str, object]:
        payload = asdict(self)
        payload["similarity"] = round(float(self.similarity), 3)
        payload["keyword_overlap"] = round(float(self.keyword_overlap), 3)
        return payload


@dataclass
class SentenceAnalysis:
    text: str
    score: float
    confidence_percent: float
    label: str
    label_key: str
    explanation: str
    query: str
    verified_text: str
    evidence: List[EvidenceItem] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)
    inconsistencies: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        payload = asdict(self)
        payload["score"] = round(float(self.score), 3)
        payload["confidence"] = round(float(self.confidence_percent), 1)
        payload["evidence"] = [item.to_dict() for item in self.evidence]
        payload["sources"] = [item.url for item in self.evidence if item.url]
        payload["metrics"] = {
            key: round(float(value), 3) for key, value in self.metrics.items()
        }
        return payload
