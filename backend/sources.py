"""Multi-source retrieval utilities for TruthLens."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional

from cache import TTLCache
from config import AppConfig
from models import EvidenceItem
from scoring import (
    entity_match_score,
    extract_entities,
    extract_query_terms,
    keyword_overlap,
    semantic_similarity,
)


GENERIC_PATTERNS = (
    "may refer to",
    "can refer to",
    "most commonly refers to",
    "free encyclopedia",
    "disambiguation",
    "surname",
    "given name",
)


class SourceFetcher:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.cache = TTLCache(ttl_seconds=config.cache_ttl_seconds)

    def _get_json(self, url: str) -> Optional[Dict[str, object]]:
        cached = self.cache.get(url)
        if cached is not None:
            return cached

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "TruthLens/2.0",
                "Accept": "application/json, text/plain;q=0.9,*/*;q=0.5",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.request_timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
                self.cache.set(url, payload)
                return payload
        except Exception:
            return None

    def fetch_wikipedia(self, query: str) -> List[EvidenceItem]:
        search_url = (
            "https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=5&srsearch="
            + urllib.parse.quote(query)
        )
        data = self._get_json(search_url) or {}
        search_results = (data.get("query") or {}).get("search") or []
        search_results = sorted(
            search_results,
            key=lambda result: (
                1 if str(result.get("title") or "").lower() == query.lower() else 0,
                keyword_overlap(query, str(result.get("title") or "")),
                -int(result.get("size", 0) or 0),
            ),
            reverse=True,
        )[:3]
        evidence: List[EvidenceItem] = []
        for result in search_results:
            title = result.get("title", "")
            if not title:
                continue
            if "disambiguation" in str(title).lower():
                continue
            summary_url = (
                "https://en.wikipedia.org/api/rest_v1/page/summary/"
                + urllib.parse.quote(str(title))
            )
            summary = self._get_json(summary_url) or {}
            extract = str(summary.get("extract") or "").strip()
            detail_url = (
                "https://en.wikipedia.org/w/api.php?action=query&prop=extracts&format=json&explaintext=1&exsentences=6&titles="
                + urllib.parse.quote(str(title))
            )
            detail = self._get_json(detail_url) or {}
            pages = ((detail.get("query") or {}).get("pages") or {})
            detail_extract = ""
            if isinstance(pages, dict):
                for page in pages.values():
                    detail_extract = str(page.get("extract") or "").strip()
                    if detail_extract:
                        break
            extract = detail_extract or extract
            if not extract:
                continue
            evidence.append(
                EvidenceItem(
                    source="Wikipedia",
                    title=str(summary.get("title") or title),
                    url=str(
                        ((summary.get("content_urls") or {}).get("desktop") or {}).get("page")
                        or f"https://en.wikipedia.org/wiki/{urllib.parse.quote(str(title))}"
                    ),
                    text=extract,
                )
            )
        return evidence

    def fetch_duckduckgo(self, query: str) -> List[EvidenceItem]:
        url = (
            "https://api.duckduckgo.com/?format=json&no_html=1&skip_disambig=1&q="
            + urllib.parse.quote(query)
        )
        data = self._get_json(url) or {}
        evidence: List[EvidenceItem] = []
        abstract = str(data.get("AbstractText") or "").strip()
        related_snippets: List[str] = []
        for topic in (data.get("RelatedTopics") or [])[:6]:
            if isinstance(topic, dict) and topic.get("Text"):
                related_snippets.append(str(topic.get("Text") or ""))
            elif isinstance(topic, dict) and topic.get("Topics"):
                for nested in topic.get("Topics", [])[:3]:
                    if nested.get("Text"):
                        related_snippets.append(str(nested.get("Text") or ""))
        long_abstract = " ".join([abstract] + related_snippets[:4]).strip()
        if abstract:
            evidence.append(
                EvidenceItem(
                    source="DuckDuckGo",
                    title=str(data.get("Heading") or "DuckDuckGo Instant Answer"),
                    url=str(data.get("AbstractURL") or ""),
                    text=long_abstract or abstract,
                )
            )

        for topic in (data.get("RelatedTopics") or [])[:4]:
            if isinstance(topic, dict) and topic.get("Text"):
                evidence.append(
                    EvidenceItem(
                        source="DuckDuckGo",
                        title="DuckDuckGo Related Topic",
                        url=str(topic.get("FirstURL") or ""),
                        text=str(topic.get("Text") or ""),
                    )
                )
            elif isinstance(topic, dict) and topic.get("Topics"):
                for nested in topic.get("Topics", [])[:2]:
                    if nested.get("Text"):
                        evidence.append(
                            EvidenceItem(
                                source="DuckDuckGo",
                                title="DuckDuckGo Related Topic",
                                url=str(nested.get("FirstURL") or ""),
                                text=str(nested.get("Text") or ""),
                            )
                        )
        return evidence[:3]

    def fetch_news(self, query: str) -> List[EvidenceItem]:
        if not self.config.news_api_key:
            return []

        url = (
            "https://newsapi.org/v2/everything?pageSize=2&sortBy=relevancy&q="
            + urllib.parse.quote(query)
            + "&apiKey="
            + urllib.parse.quote(self.config.news_api_key)
        )
        data = self._get_json(url) or {}
        evidence: List[EvidenceItem] = []
        for article in (data.get("articles") or [])[:2]:
            snippet = " ".join(
                value.strip()
                for value in [
                    str(article.get("title") or ""),
                    str(article.get("description") or ""),
                    str(article.get("content") or ""),
                ]
                if value and value.strip()
            ).strip()
            if not snippet:
                continue
            evidence.append(
                EvidenceItem(
                    source="NewsAPI",
                    title=str(article.get("source", {}).get("name") or "NewsAPI"),
                    url=str(article.get("url") or ""),
                    text=snippet,
                )
            )
        return evidence

    def fetch(self, query: str, include_news: bool = True) -> List[EvidenceItem]:
        tasks = {
            "wikipedia": lambda: self.fetch_wikipedia(query),
            "duckduckgo": lambda: self.fetch_duckduckgo(query),
        }
        if include_news:
            tasks["news"] = lambda: self.fetch_news(query)

        results: List[EvidenceItem] = []
        with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
            futures = {executor.submit(func): name for name, func in tasks.items()}
            for future in as_completed(futures):
                try:
                    results.extend(future.result())
                except Exception:
                    continue

        deduped: List[EvidenceItem] = []
        seen = set()
        for item in results:
            key = (item.source, item.url, item.text[:120])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped[:5]

    def _query_candidates(self, sentence: str, query: str) -> List[str]:
        sentence_entities = extract_entities(sentence, self.config.spacy_model)
        candidates: List[str] = []

        def add_candidate(value: str) -> None:
            cleaned = " ".join((value or "").split()).strip()
            if not cleaned:
                return
            lowered = cleaned.lower()
            if lowered not in {item.lower() for item in candidates}:
                candidates.append(cleaned)

        add_candidate(query)
        if sentence_entities["names"]:
            add_candidate(" ".join(sentence_entities["names"][:2] + sentence_entities["dates"][:1]))
            add_candidate(sentence_entities["names"][0])

        trimmed_terms = extract_query_terms(sentence, self.config.spacy_model, limit=6)
        if trimmed_terms:
            add_candidate(" ".join(trimmed_terms))

        return candidates[:3]

    def _split_sentences(self, text: str) -> List[str]:
        return [
            cleaned
            for cleaned in (
                " ".join(chunk.split()).strip()
                for chunk in re.split(r"(?<=[.!?])\s+", text or "")
            )
            if len(cleaned) >= 20
        ]

    def _chunk_text(self, text: str) -> List[str]:
        sentences = self._split_sentences(text)
        if not sentences:
            return []

        # Keep evidence local to the claim instead of comparing against a whole page.
        if len(sentences) <= 3:
            return [" ".join(sentences)]

        chunks: List[str] = []
        for window in (2, 3):
            for index in range(len(sentences) - window + 1):
                chunk = " ".join(sentences[index : index + window]).strip()
                if chunk:
                    chunks.append(chunk)

        seen = set()
        ordered: List[str] = []
        for chunk in chunks:
            if chunk in seen:
                continue
            seen.add(chunk)
            ordered.append(chunk)
        return ordered

    def _looks_generic(self, item: EvidenceItem, sentence: str) -> bool:
        haystack = f"{item.title} {item.text}".lower()
        if any(pattern in haystack for pattern in GENERIC_PATTERNS):
            return True

        if keyword_overlap(sentence, haystack) < 0.12 and len(haystack) > 220:
            return True
        return False

    def _best_chunk_match(self, sentence: str, item: EvidenceItem) -> Optional[EvidenceItem]:
        if self._looks_generic(item, sentence):
            return None

        sentence_entities = extract_entities(sentence, self.config.spacy_model)
        chunks = self._chunk_text(item.text) or [item.text]
        best_item: Optional[EvidenceItem] = None
        best_rank = -1.0

        for chunk in chunks:
            similarity = semantic_similarity(sentence, chunk, self.config.embedding_model)
            if similarity < 0.3:
                continue

            overlap = keyword_overlap(sentence, chunk)
            chunk_entities = extract_entities(chunk, self.config.spacy_model)
            entity_score = entity_match_score(sentence_entities, [chunk_entities])
            rank = 0.65 * similarity + 0.2 * overlap + 0.15 * entity_score

            if rank > best_rank:
                best_rank = rank
                best_item = EvidenceItem(
                    source=item.source,
                    title=item.title,
                    url=item.url,
                    text=chunk,
                    similarity=similarity,
                    keyword_overlap=overlap,
                )

        return best_item

    def fetch_relevant(
        self,
        sentence: str,
        query: str,
        include_news: bool = True,
        limit: int = 5,
    ) -> List[EvidenceItem]:
        # Retrieve broadly first, then rerank using sentence-level evidence quality.
        raw_items: List[EvidenceItem] = []
        for candidate in self._query_candidates(sentence, query):
            raw_items.extend(self.fetch(candidate, include_news=include_news))
        ranked: List[tuple[float, EvidenceItem]] = []
        sentence_entities = extract_entities(sentence, self.config.spacy_model)

        for item in raw_items:
            best_chunk = self._best_chunk_match(sentence, item)
            if best_chunk is None:
                continue

            chunk_entities = extract_entities(best_chunk.text, self.config.spacy_model)
            entity_score = entity_match_score(sentence_entities, [chunk_entities])
            rank = (
                0.65 * best_chunk.similarity
                + 0.2 * best_chunk.keyword_overlap
                + 0.15 * entity_score
            )
            ranked.append((rank, best_chunk))

        ranked.sort(
            key=lambda pair: (pair[0], pair[1].similarity, pair[1].keyword_overlap),
            reverse=True,
        )

        filtered: List[EvidenceItem] = []
        seen = set()
        for _, item in ranked:
            key = (item.source, item.url, item.text[:160])
            if key in seen:
                continue
            seen.add(key)
            filtered.append(item)
            if len(filtered) >= max(3, min(limit, 5)):
                break
        return filtered
