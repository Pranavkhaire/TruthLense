"""Hybrid factual scoring with optional SentenceTransformers and spaCy support."""

from __future__ import annotations

import math
import re
from collections import Counter
import hashlib
from statistics import mean, pstdev
from typing import Dict, Iterable, List, Sequence, Set, Tuple


STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "but",
    "if",
    "then",
    "with",
    "without",
    "for",
    "from",
    "into",
    "onto",
    "than",
    "that",
    "this",
    "these",
    "those",
    "have",
    "has",
    "had",
    "been",
    "being",
    "their",
    "there",
    "were",
    "was",
    "will",
    "would",
    "should",
    "could",
    "over",
    "under",
    "about",
    "after",
    "before",
    "because",
    "while",
    "where",
    "which",
    "when",
    "what",
    "who",
    "whom",
    "whose",
    "why",
    "how",
    "also",
    "just",
    "into",
    "your",
    "they",
    "them",
    "themself",
    "it",
    "its",
    "are",
    "is",
    "be",
    "to",
    "of",
    "in",
    "on",
    "at",
    "by",
    "as",
}

_SPACY_NLP = None
_SPACY_ATTEMPTED = False
_EMBED_MODEL = None
_EMBED_ATTEMPTED = False


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def tokenize(text: str) -> List[str]:
    return [
        token
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']+", (text or "").lower())
        if len(token) > 2 and token not in STOPWORDS
    ]


def extract_query_terms(sentence: str, model_name: str = "en_core_web_sm", limit: int = 10) -> List[str]:
    """Build a compact, retrieval-friendly query from the most meaningful terms."""

    text = normalize(sentence)
    if not text:
        return []

    entities = extract_entities(text, model_name)
    ordered_terms: List[str] = []

    def add_term(value: str) -> None:
        cleaned = normalize(value)
        if not cleaned:
            return
        lowered = cleaned.lower()
        if lowered in {item.lower() for item in ordered_terms}:
            return
        ordered_terms.append(cleaned)

    for value in entities["names"] + entities["dates"] + entities["numbers"]:
        add_term(value)

    nlp = _load_spacy_model(model_name)
    if nlp is not None:
        try:
            doc = nlp(text)
            for token in doc:
                candidate = normalize(token.text)
                lowered = candidate.lower()
                if (
                    token.is_space
                    or token.is_punct
                    or lowered in STOPWORDS
                    or len(candidate) <= 2
                ):
                    continue
                if token.pos_ in {"PROPN", "NOUN", "VERB", "ADJ", "NUM"}:
                    add_term(candidate)
        except Exception:
            pass
    else:
        for match in re.findall(r"\b[A-Z][a-zA-Z0-9&.-]*(?:\s+[A-Z][a-zA-Z0-9&.-]*)*\b", text):
            add_term(match)
        for match in re.findall(r"\b(?:19|20)\d{2}\b", text):
            add_term(match)
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']+", text):
            lowered = token.lower()
            if lowered not in STOPWORDS and len(token) > 2:
                add_term(token)

    return ordered_terms[:limit]


def build_query(sentence: str, model_name: str = "en_core_web_sm") -> str:
    query_terms = extract_query_terms(sentence, model_name=model_name)
    if query_terms:
        return " ".join(query_terms)
    return normalize(sentence)[:120]


def keyword_set(text: str) -> Set[str]:
    return set(tokenize(text))


def keyword_overlap(sentence: str, reference: str) -> float:
    sentence_tokens = keyword_set(sentence)
    if not sentence_tokens:
        return 0.0
    overlap = sentence_tokens.intersection(keyword_set(reference))
    return len(overlap) / len(sentence_tokens)


def lexical_cosine(text_a: str, text_b: str) -> float:
    tokens_a = tokenize(text_a)
    tokens_b = tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0

    counts_a = Counter(tokens_a)
    counts_b = Counter(tokens_b)
    vocab = set(counts_a) | set(counts_b)

    dot = sum(counts_a.get(token, 0) * counts_b.get(token, 0) for token in vocab)
    mag_a = math.sqrt(sum(count ** 2 for count in counts_a.values()))
    mag_b = math.sqrt(sum(count ** 2 for count in counts_b.values()))
    if not mag_a or not mag_b:
        return 0.0
    return dot / (mag_a * mag_b)


def _load_embedding_model(model_name: str):
    global _EMBED_MODEL, _EMBED_ATTEMPTED
    if _EMBED_ATTEMPTED:
        return _EMBED_MODEL

    _EMBED_ATTEMPTED = True
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        _EMBED_MODEL = SentenceTransformer(model_name)
    except Exception:
        _EMBED_MODEL = None
    return _EMBED_MODEL


def semantic_similarity(text_a: str, text_b: str, model_name: str) -> float:
    model = _load_embedding_model(model_name)
    if model is None:
        return lexical_cosine(text_a, text_b)

    try:
        emb_a, emb_b = model.encode([text_a, text_b], normalize_embeddings=True)
        return float(sum(float(a) * float(b) for a, b in zip(emb_a, emb_b)))
    except Exception:
        return lexical_cosine(text_a, text_b)


def _load_spacy_model(model_name: str):
    global _SPACY_NLP, _SPACY_ATTEMPTED
    if _SPACY_ATTEMPTED:
        return _SPACY_NLP

    _SPACY_ATTEMPTED = True
    try:
        import spacy  # type: ignore

        _SPACY_NLP = spacy.load(model_name)
    except Exception:
        _SPACY_NLP = None
    return _SPACY_NLP


def extract_entities(text: str, model_name: str = "en_core_web_sm") -> Dict[str, List[str]]:
    nlp = _load_spacy_model(model_name)
    if nlp is not None:
        try:
            doc = nlp(text)
            names = []
            dates = []
            numbers = []
            for ent in doc.ents:
                cleaned = normalize(ent.text)
                if not cleaned:
                    continue
                if ent.label_ in {"PERSON", "ORG", "GPE", "LOC", "EVENT", "WORK_OF_ART"}:
                    names.append(cleaned)
                elif ent.label_ in {"DATE", "TIME"}:
                    dates.append(cleaned)
                elif ent.label_ in {"CARDINAL", "QUANTITY", "MONEY", "PERCENT", "ORDINAL"}:
                    numbers.append(cleaned)
            return {
                "names": _dedupe(names),
                "dates": _dedupe(dates),
                "numbers": _dedupe(numbers),
            }
        except Exception:
            pass

    names = re.findall(r"\b(?:[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+|[A-Z]{2,})\b", text or "")
    dates = re.findall(
        r"\b(?:\d{4}|\d{1,2}\s+[A-Z][a-z]+\s+\d{4}|[A-Z][a-z]+\s+\d{1,2},\s+\d{4})\b",
        text or "",
    )
    numbers = re.findall(r"\b\d[\d,]*(?:\.\d+)?%?\b", text or "")
    return {"names": _dedupe(names), "dates": _dedupe(dates), "numbers": _dedupe(numbers)}


def _dedupe(values: Iterable[str]) -> List[str]:
    seen = set()
    ordered = []
    for value in values:
        lowered = value.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        ordered.append(value)
    return ordered


def entity_match_score(
    sentence_entities: Dict[str, List[str]], evidence_entities: Sequence[Dict[str, List[str]]]
) -> float:
    targets = sentence_entities["names"] + sentence_entities["dates"] + sentence_entities["numbers"]
    if not targets:
        return 0.5

    evidence_text = " ".join(
        " ".join(item["names"] + item["dates"] + item["numbers"]) for item in evidence_entities
    ).lower()
    matched = sum(1 for item in targets if item.lower() in evidence_text)
    return matched / max(1, len(targets))


def detect_inconsistencies(
    sentence_entities: Dict[str, List[str]],
    evidence_entities: Sequence[Dict[str, List[str]]],
    sentence: str,
    evidence_texts: Sequence[str],
    evidence_similarities: Sequence[float],
) -> List[str]:
    inconsistencies: List[str] = []
    if not evidence_entities:
        return inconsistencies

    lowered_sentence = (sentence or "").lower()
    anchors = [
        token
        for token in [
            "born",
            "died",
            "invented",
            "discovered",
            "founded",
            "created",
            "won",
            "served",
            "elected",
            "launched",
            "released",
        ]
        if token in lowered_sentence
    ]
    anchor_matched = not anchors or any(
        any(anchor in (text or "").lower() for anchor in anchors) for text in evidence_texts
    )
    evidence_is_strong = max(evidence_similarities or [0.0]) >= 0.45

    evidence_dates = {item.lower() for entities in evidence_entities for item in entities["dates"]}
    evidence_numbers = {
        item.lower() for entities in evidence_entities for item in entities["numbers"]
    }
    evidence_names = {item.lower() for entities in evidence_entities for item in entities["names"]}

    for date in sentence_entities["dates"]:
        if evidence_is_strong and anchor_matched and evidence_dates and date.lower() not in evidence_dates:
            inconsistencies.append(f"Date mismatch around '{date}'.")

    for number in sentence_entities["numbers"]:
        if evidence_is_strong and anchor_matched and evidence_numbers and number.lower() not in evidence_numbers:
            inconsistencies.append(f"Numerical inconsistency around '{number}'.")

    for name in sentence_entities["names"]:
        if evidence_names and name.lower() not in evidence_names:
            inconsistencies.append(f"Name mismatch around '{name}'.")

    return _dedupe(inconsistencies)


def detect_risk_patterns(sentence: str, sentence_entities: Dict[str, List[str]], evidence_entities: Sequence[Dict[str, List[str]]]) -> List[str]:
    warnings: List[str] = []
    lowered = (sentence or "").lower()
    evidence_names = {item.lower() for entities in evidence_entities for item in entities["names"]}

    if re.search(r"\b(always|never|everyone|nobody|all|none)\b", lowered):
        warnings.append("Absolute claim wording reduces confidence.")

    if re.search(r"\b(he|she|they|it)\b.*\b(invented|discovered|founded|created)\b", lowered):
        warnings.append("Attribution claim uses an unresolved subject.")

    if re.search(r"\b(invented|discovered|founded|created)\b", lowered) and not sentence_entities["names"] and evidence_names:
        warnings.append("Attribution claim lacks a named subject while evidence names a person or organization.")

    return _dedupe(warnings)


def source_agreement_score(similarities: Sequence[float], entity_score: float) -> Tuple[float, float, float]:
    if not similarities:
        return 0.0, 0.0, 1.0

    avg = mean(similarities)
    variance = pstdev(similarities) if len(similarities) > 1 else 0.0
    agreement = max(0.0, min(1.0, avg * (1.0 - min(variance, 1.0)) * (0.7 + 0.3 * entity_score)))
    return agreement, avg, variance


def compute_confidence(
    best_similarity: float,
    sentence: str,
    entity_match: float,
    source_agreement: float,
    keyword_overlap_score: float,
    supporting_source_count: int = 0,
    contradiction_count: int = 0,
    caution_count: int = 0,
) -> Tuple[float, float]:
    """Blend evidence signals into a dynamic, stable confidence score."""

    has_evidence = best_similarity > 0.0 or source_agreement > 0.0 or supporting_source_count > 0
    if has_evidence:
        confidence = (
            0.5 * best_similarity
            + 0.2 * entity_match
            + 0.2 * source_agreement
            + 0.1 * keyword_overlap_score
        )
    else:
        # Heuristic fallback when retrieval fails completely.
        confidence = 0.5 + (keyword_overlap_score * 0.2) + (entity_match * 0.2)
        if contradiction_count:
            confidence -= 0.08

    confidence = max(0.0, confidence) ** 0.5

    if best_similarity > 0.7 and entity_match >= 0.7:
        confidence += 0.1
    elif supporting_source_count >= 2 and best_similarity > 0.55:
        confidence += 0.03

    confidence -= min(0.15, contradiction_count * 0.08)
    confidence -= min(0.05, caution_count * 0.02)

    # Keep the small variation deterministic so repeated runs of the same
    # sentence stay stable while different sentences avoid identical outputs.
    digest = hashlib.sha1(
        f"{sentence}|{best_similarity:.4f}|{entity_match:.4f}|{source_agreement:.4f}|{keyword_overlap_score:.4f}".encode("utf-8")
    ).hexdigest()
    jitter = ((int(digest[:6], 16) / 0xFFFFFF) * 0.06) - 0.03
    confidence += jitter
    confidence = max(0.0, min(1.0, confidence))

    if not has_evidence:
        confidence = max(0.45, min(0.65, confidence))

    return confidence, round(confidence * 100, 1)


def is_hallucination_risk(score: float, best_similarity: float, evidence_count: int, contradiction_count: int) -> bool:
    return best_similarity < 0.25 and contradiction_count > 0 and (evidence_count == 0 or score < 0.56)


def get_label(score: float, low_threshold: float, high_threshold: float, best_similarity: float, evidence_count: int, contradiction_count: int) -> Tuple[str, str]:
    if score > 0.8:
        return "high", "High Confidence ✅"
    if score > 0.6:
        return "likely_correct", "Likely Correct ⚠️"
    return "possible_hallucination", "Possible Hallucination ❌"


def risk_level(overall_score: float) -> str:
    if overall_score >= 0.72:
        return "Low"
    if overall_score >= 0.45:
        return "Medium"
    return "High"


def summarize_explanation(
    score: float,
    metrics: Dict[str, float],
    inconsistencies: Sequence[str],
    evidence_count: int,
) -> str:
    if evidence_count == 0:
        return "No reliable sources were retrieved, so confidence is mostly heuristic."

    strongest_metric = max(metrics.items(), key=lambda item: item[1])[0]
    weakest_metric = min(metrics.items(), key=lambda item: item[1])[0]

    if inconsistencies:
        return (
            f"Evidence conflicts with the claim; {inconsistencies[0]} "
            f"Strongest signal: {strongest_metric.replace('_', ' ')}."
        )

    if score >= 0.75:
        return (
            f"Multiple sources broadly agree with the claim. "
            f"Best signal: {strongest_metric.replace('_', ' ')}."
        )

    return (
        f"The claim has meaningful support, but {weakest_metric.replace('_', ' ')} is softer "
        f"than the strongest evidence."
    )
