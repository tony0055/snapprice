from typing import Any, Dict, List, Optional, Sequence

from embedding_service import (
    PROMPT_DOCUMENT,
    PROMPT_SEARCH_QUERY,
    EmbeddingService,
)

RANKED_BY_EMBEDDING = "embedding"
RANKED_BY_SOURCE_ORDER = "source_order"

VISUAL_RERANK_LIMIT = 18

WEIGHTS_IMAGE_AND_TEXT = {"visual": 0.55, "cross": 0.25, "text": 0.20}
WEIGHTS_IMAGE_ONLY = {"visual": 0.75, "image_title": 0.25}
WEIGHTS_TEXT_ONLY = {"cross": 0.60, "text": 0.40}


class ReferenceRanker:

    def __init__(self, embedding_service: Optional[EmbeddingService] = None):
        self.embeddings = embedding_service or EmbeddingService()

    def status(self) -> Dict[str, Any]:
        return self.embeddings.status_without_loading()

    def rank(
        self,
        items: Sequence[Dict[str, Any]],
        query_text: str = "",
        image_bytes: Optional[bytes] = None,
        limit: int = 24,
    ) -> Dict[str, Any]:
        candidates = [dict(item) for item in items]
        if not candidates:
            return self._source_order_result([], limit)

        if not self.embeddings.status_without_loading()["available"]:
            self.embeddings.start_background_load()
            return self._source_order_result(candidates, limit)

        query_vector = self.embeddings.embed_query_text(query_text) if query_text.strip() else None
        image_vector = self.embeddings.embed_image_bytes(image_bytes) if image_bytes else None

        if query_vector is None and image_vector is None:
            return self._source_order_result(candidates, limit)

        title_vectors = self.embeddings.embed_texts(
            [self._document_text(item) for item in candidates],
            prompt_name=PROMPT_DOCUMENT,
        ) or [None] * len(candidates)

        shortlist = self._visual_shortlist(candidates, title_vectors, query_vector)
        thumbnail_urls = [
            candidates[index].get("thumbnail", "") if index in shortlist else ""
            for index in range(len(candidates))
        ]
        thumbnail_vectors = self.embeddings.embed_image_urls(thumbnail_urls) or [None] * len(candidates)

        weights = self._weights_for(query_vector is not None, image_vector is not None)
        scored = 0

        for index, item in enumerate(candidates):
            thumbnail_vector = thumbnail_vectors[index]
            title_vector = title_vectors[index]

            visual = self.embeddings.cosine_or_zero(image_vector, thumbnail_vector)
            cross = self.embeddings.cosine_or_zero(query_vector, thumbnail_vector)
            text = self.embeddings.cosine_or_zero(query_vector, title_vector)
            image_title = self.embeddings.cosine_or_zero(image_vector, title_vector)

            components = {
                "visual": visual,
                "cross": cross,
                "text": text,
                "image_title": image_title,
            }
            total_weight = sum(weights.values())
            blended = sum(weights[key] * components[key] for key in weights)
            item["match_score"] = round(blended / total_weight, 4) if total_weight > 0 else 0.0

            if any(components[key] != 0.0 for key in weights):
                item["match_basis"] = self._describe_basis(weights, components)
                scored += 1
            else:
                item["match_basis"] = "임베딩 비교 불가 (썸네일을 받지 못함)"

            item["score_visual"] = round(visual, 4)
            item["score_cross"] = round(cross, 4)
            item["score_text"] = round(text, 4)

        if scored == 0:
            return self._source_order_result(candidates, limit)

        candidates.sort(key=lambda item: (-item.get("match_score", 0.0), item.get("source_rank", 0)))
        return {
            "items": candidates[:limit],
            "ranked_by": RANKED_BY_EMBEDDING,
            "engine": self.embeddings.status_without_loading()["engine"],
            "scored_count": scored,
        }

    def _visual_shortlist(
        self,
        candidates: Sequence[Dict[str, Any]],
        title_vectors: Sequence[Optional[List[float]]],
        query_vector: Optional[List[float]],
    ) -> set:
        """
        썸네일 임베딩은 장당 수백 ms가 들고 텍스트는 거의 공짜라, 값싼 텍스트 1차로
        후보를 줄인 뒤 그 상위에만 시각 재정렬을 걸어 콜드 응답을 줄인다.
        이미지만 입력된 경우에는 비교할 질의 벡터가 없으므로 소스 순위를 그대로 쓴다.
        """
        if len(candidates) <= VISUAL_RERANK_LIMIT:
            return set(range(len(candidates)))

        if query_vector is None:
            ordered = sorted(
                range(len(candidates)),
                key=lambda index: candidates[index].get("source_rank", 0),
            )
        else:
            ordered = sorted(
                range(len(candidates)),
                key=lambda index: -self.embeddings.cosine_or_zero(query_vector, title_vectors[index]),
            )
        return set(ordered[:VISUAL_RERANK_LIMIT])

    def _source_order_result(self, candidates: Sequence[Dict[str, Any]], limit: int) -> Dict[str, Any]:
        status = self.embeddings.status_without_loading()
        return {
            "items": self._interleave_by_source(candidates)[:limit] if candidates else [],
            "ranked_by": RANKED_BY_SOURCE_ORDER,
            "engine": status["engine"],
            "embedding_loading": status["loading"],
            "embedding_enabled": status["enabled"],
            "embedding_reason": status["reason"],
            "scored_count": 0,
        }

    @staticmethod
    def _weights_for(has_text: bool, has_image: bool) -> Dict[str, float]:
        if has_image and has_text:
            return dict(WEIGHTS_IMAGE_AND_TEXT)
        if has_image:
            return dict(WEIGHTS_IMAGE_ONLY)
        return dict(WEIGHTS_TEXT_ONLY)

    @staticmethod
    def _describe_basis(weights: Dict[str, float], components: Dict[str, float]) -> str:
        labels = {
            "visual": "입력 이미지와 썸네일 유사도",
            "cross": "검색어와 썸네일 교차 유사도",
            "text": "검색어와 제목 유사도",
            "image_title": "입력 이미지와 제목 교차 유사도",
        }
        active = [
            f"{labels[key]} {components[key]:.2f}"
            for key in weights
            if components[key] != 0.0
        ]
        missing = [labels[key] for key in weights if components[key] == 0.0]
        summary = " · ".join(active) if active else "임베딩 비교 불가"
        if missing and active:
            summary += f" (미산출: {', '.join(missing)})"
        return summary

    @staticmethod
    def _document_text(item: Dict[str, Any]) -> str:
        title = (item.get("title") or "").strip() or "none"
        body_parts = [
            (item.get("description") or "").strip(),
            (item.get("creator") or "").strip(),
            (item.get("provider") or "").strip(),
        ]
        body = " ".join(part for part in body_parts if part) or title
        return f"title: {title} | text: {body}"

    @staticmethod
    def _interleave_by_source(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        buckets: Dict[str, List[Dict[str, Any]]] = {}
        for item in items:
            buckets.setdefault(item.get("source_key", "unknown"), []).append(item)
        for bucket in buckets.values():
            bucket.sort(key=lambda item: item.get("source_rank", 0))

        ordered: List[Dict[str, Any]] = []
        depth = 0
        while True:
            added = False
            for bucket in buckets.values():
                if depth < len(bucket):
                    ordered.append(bucket[depth])
                    added = True
            if not added:
                break
            depth += 1
        return ordered
