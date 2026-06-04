"""Core verification pipeline for TruthLens."""

from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Dict, List, Sequence

from cache import TTLCache
from config import AppConfig
from models import EvidenceItem, SentenceAnalysis
from scoring import (
    build_query,
    compute_confidence,
    detect_inconsistencies,
    detect_risk_patterns,
    entity_match_score,
    extract_entities,
    get_label,
    keyword_overlap,
    risk_level,
    semantic_similarity,
    source_agreement_score,
    summarize_explanation,
)
from sources import SourceFetcher


SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[\"'“”A-Z0-9])")


class Verifier:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.source_fetcher = SourceFetcher(config)
        self.analysis_cache = TTLCache(ttl_seconds=config.cache_ttl_seconds)

    def split_sentences(self, text: str) -> List[str]:
        chunks = SENTENCE_RE.split((text or "").strip())
        cleaned = []
        for chunk in chunks:
            sentence = " ".join(chunk.split()).strip()
            if len(sentence) >= 20:
                cleaned.append(sentence)
        return cleaned

    def analyze_text(self, text: str, options: Dict[str, object]) -> Dict[str, object]:
        thresholds = options.get("thresholds") or {}
        low_threshold = float(thresholds.get("low", self.config.default_low_threshold))
        high_threshold = float(thresholds.get("high", self.config.default_high_threshold))
        include_news = bool(options.get("includeNews", True))

        cache_key = hashlib.sha1(
            f"{text}|{low_threshold:.3f}|{high_threshold:.3f}|{include_news}".encode("utf-8")
        ).hexdigest()
        cached = self.analysis_cache.get(cache_key)
        if cached is not None:
            return {**cached, "cached": True}

        sentences = self.split_sentences(text)
        if not sentences:
            raise ValueError("No analyzable sentences found.")

        with ThreadPoolExecutor(max_workers=min(self.config.max_workers, len(sentences))) as executor:
            items = list(executor.map(lambda sentence: self.analyze_sentence(sentence, low_threshold, high_threshold, include_news), sentences))

        overall_score = sum(item.score for item in items) / max(1, len(items))
        possible_hallucinations = sum(1 for item in items if item.label_key == "possible_hallucination")
        payload = {
            "sentences": [item.to_dict() for item in items],
            "overall_score": round(overall_score, 3),
            "risk_level": "High" if possible_hallucinations else risk_level(max(overall_score, 0.5)),
            "flagged_sentences": possible_hallucinations,
            "sentence_count": len(items),
            "thresholds": {"low": round(low_threshold, 3), "high": round(high_threshold, 3)},
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "cached": False,
        }
        self.analysis_cache.set(cache_key, payload)
        return payload

    def analyze_sentence(
        self,
        sentence: str,
        low_threshold: float,
        high_threshold: float,
        include_news: bool,
    ) -> SentenceAnalysis:
        query = build_query(sentence, self.config.spacy_model)
        evidence = self.source_fetcher.fetch_relevant(
            sentence=sentence,
            query=query,
            include_news=include_news,
        )
        sentence_entities = extract_entities(sentence, self.config.spacy_model)
        similarities: List[float] = []
        for item in evidence:
            if item.similarity <= 0.0:
                item.similarity = semantic_similarity(sentence, item.text, self.config.embedding_model)
            if item.keyword_overlap <= 0.0:
                item.keyword_overlap = keyword_overlap(sentence, item.text)
            similarities.append(item.similarity)

        best_evidence = max(evidence, key=lambda item: item.similarity, default=None)
        best_similarity = best_evidence.similarity if best_evidence else 0.0
        best_overlap = best_evidence.keyword_overlap if best_evidence else 0.0
        best_evidence_entities = (
            [extract_entities(best_evidence.text, self.config.spacy_model)]
            if best_evidence
            else []
        )

        # Confidence and contradiction checks now follow the strongest chunk only.
        entity_score = entity_match_score(sentence_entities, best_evidence_entities)
        agreement_score, average_similarity, similarity_variance = source_agreement_score(
            similarities, entity_score
        )
        contradictions = detect_inconsistencies(
            sentence_entities,
            best_evidence_entities,
            sentence,
            [best_evidence.text] if best_evidence else [],
            [best_similarity] if best_evidence else [],
        )
        caution_flags = detect_risk_patterns(sentence, sentence_entities, best_evidence_entities)
        support_count = sum(1 for score in similarities if score >= 0.55)
        confidence, confidence_percent = compute_confidence(
            best_similarity=best_similarity,
            sentence=sentence,
            entity_match=entity_score,
            source_agreement=agreement_score,
            keyword_overlap_score=best_overlap,
            supporting_source_count=support_count,
            contradiction_count=len(contradictions),
            caution_count=len(caution_flags),
        )
        strong_evidence_count = sum(1 for score in similarities if score >= 0.35)
        label_key, label = get_label(
            confidence,
            low_threshold,
            high_threshold,
            best_similarity,
            strong_evidence_count,
            len(contradictions),
        )

        ordered_evidence = sorted(
            evidence, key=lambda item: (item.similarity, item.keyword_overlap), reverse=True
        )[:5]
        verified_text = ordered_evidence[0].text if ordered_evidence else ""
        metrics = {
            "semantic": best_similarity,
            "best_similarity": best_similarity,
            "average_similarity": average_similarity,
            "entity_match": entity_score,
            "source_agreement": agreement_score,
            "keyword_overlap": best_overlap,
            "similarity_variance": similarity_variance,
            "supporting_sources": float(support_count),
            "confidence_percent": confidence_percent,
        }
        if not ordered_evidence:
            explanation = (
                "No strong matching source was retrieved, so confidence is based on sentence heuristics."
            )
        else:
            explanation = summarize_explanation(
                confidence,
                metrics,
                contradictions + caution_flags,
                len(ordered_evidence),
            )

        print(
            "[TruthLens][debug]",
            json.dumps(
                {
                    "sentence": sentence,
                    "query": query,
                    "similarities": [round(score, 4) for score in similarities],
                    "entity_match": round(entity_score, 4),
                    "source_agreement": round(agreement_score, 4),
                    "keyword_overlap": round(best_overlap, 4),
                    "confidence": round(confidence, 4),
                    "evidence_count": len(ordered_evidence),
                },
                ensure_ascii=True,
            ),
        )

        return SentenceAnalysis(
            text=sentence,
            score=confidence,
            confidence_percent=confidence_percent,
            label=label,
            label_key=label_key,
            explanation=explanation,
            query=query,
            verified_text=verified_text,
            evidence=ordered_evidence,
            metrics=metrics,
            inconsistencies=contradictions + caution_flags,
        )

    def correction_for_text(self, text: str) -> Dict[str, object]:
        result = self.analyze_sentence(
            sentence=text,
            low_threshold=self.config.default_low_threshold,
            high_threshold=self.config.default_high_threshold,
            include_news=True,
        )
        correction = result.verified_text or "No strong correction could be assembled from the available sources."
        return {
            "correction": correction,
            "query": result.query,
            "inconsistencies": result.inconsistencies,
            "sources": [item.to_dict() for item in result.evidence],
        }
