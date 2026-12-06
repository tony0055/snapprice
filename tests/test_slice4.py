import unittest
import sys
from pathlib import Path
from unittest.mock import patch

FINAL_PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FINAL_PROJECT_DIR))

from backend_test_support import setup_api
import app as app_module
from app import app
from embedding_service import EmbeddingService
from reference_ranker import (
    RANKED_BY_EMBEDDING,
    RANKED_BY_SOURCE_ORDER,
    VISUAL_RERANK_LIMIT,
    ReferenceRanker,
)
from reference_service import ReferenceService


OPENVERSE_PAYLOAD = {
    "results": [
        {
            "id": "abc",
            "title": "Neon City",
            "foreign_landing_url": "https://flickr.com/photos/1",
            "url": "https://live.staticflickr.com/1.jpg",
            "thumbnail": "https://api.openverse.org/v1/images/abc/thumb/",
            "creator": "Someone",
            "license": "by-nc",
            "license_version": "2.0",
            "license_url": "https://creativecommons.org/licenses/by-nc/2.0/",
            "provider": "flickr",
            "width": 800,
            "height": 600,
        }
    ]
}

YOUTUBE_PAYLOAD = {
    "items": [
        {
            "id": {"videoId": "XYZ123"},
            "snippet": {
                "title": "Cyberpunk b-roll",
                "channelTitle": "Studio",
                "description": "night city footage",
                "publishedAt": "2026-01-01T00:00:00Z",
                "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/XYZ123/hq.jpg", "width": 480, "height": 360}},
            },
        }
    ]
}


class StubEmbeddings:
    def __init__(self, vectors, available=True):
        self.vectors = vectors
        self.available = available
        self.embedded_image_urls = []

    def status_without_loading(self):
        return {
            "available": self.available,
            "enabled": True,
            "engine": "stub",
            "loading": False,
            "reason": "",
        }

    def start_background_load(self):
        return False

    def embed_query_text(self, text):
        return self.vectors.get("query")

    def embed_image_bytes(self, data):
        return self.vectors.get("input_image")

    def embed_texts(self, texts, prompt_name=None):
        return [self.vectors["titles"].get(text.split("|")[0].strip()) for text in texts]

    def embed_image_urls(self, urls):
        self.embedded_image_urls = [url for url in urls if url]
        return [self.vectors["thumbs"].get(url) for url in urls]

    @staticmethod
    def cosine_or_zero(left, right):
        return EmbeddingService.cosine_or_zero(left, right)


def candidate(ref_id, title, thumbnail, source_key="openverse", rank=0, kind="image"):
    return {
        "ref_id": ref_id,
        "kind": kind,
        "title": title,
        "thumbnail": thumbnail,
        "link": f"https://example.com/{ref_id}",
        "source": "Test",
        "source_key": source_key,
        "provider": "Test",
        "creator": "",
        "license": "CC0",
        "license_url": "",
        "width": 0,
        "height": 0,
        "duration_seconds": 0,
        "source_rank": rank,
    }


class TestSnapPriceSlice4(unittest.TestCase):
    """SnapPrice Vertical Slice 4 (레퍼런스 탐색 · EmbeddingGemma 2 재정렬) 테스트"""

    def setUp(self):
        setup_api(self, app_module)
        self.service = ReferenceService(sources="openverse,wikimedia,youtube,pexels")

    def test_cosine_returns_zero_instead_of_raising_on_bad_input(self):
        self.assertAlmostEqual(EmbeddingService.cosine_or_zero([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(EmbeddingService.cosine_or_zero([1.0, 0.0], [0.0, 1.0]), 0.0)
        self.assertEqual(EmbeddingService.cosine_or_zero([1.0, 0.0], [1.0]), 0.0)
        self.assertEqual(EmbeddingService.cosine_or_zero(None, [1.0]), 0.0)
        self.assertEqual(EmbeddingService.cosine_or_zero([0.0, 0.0], [1.0, 0.0]), 0.0)

    def test_disabled_embedding_service_degrades_without_raising(self):
        service = EmbeddingService(enabled=False)
        status = service.status_without_loading()
        self.assertFalse(status["available"])
        self.assertFalse(status["enabled"])
        self.assertIsNone(service.embed_texts(["hello"]))
        self.assertIsNone(service.embed_query_text("hello"))
        self.assertIsNone(service.embed_image_bytes(b"not-an-image"))
        self.assertIsNone(service.embed_image_urls(["https://example.com/a.jpg"]))

    def test_unsupported_truncate_dim_falls_back_to_native(self):
        self.assertEqual(EmbeddingService(truncate_dim=777, enabled=False).truncate_dim, 768)
        self.assertEqual(EmbeddingService(truncate_dim=256, enabled=False).truncate_dim, 256)

    def test_ranker_falls_back_to_source_order_without_model(self):
        ranker = ReferenceRanker(StubEmbeddings({}, available=False))
        items = [
            candidate("a", "A", "https://t/a.jpg", source_key="openverse", rank=0),
            candidate("b", "B", "https://t/b.jpg", source_key="youtube", rank=0),
            candidate("c", "C", "https://t/c.jpg", source_key="openverse", rank=1),
        ]
        result = ranker.rank(items, query_text="anything", limit=10)
        self.assertEqual(result["ranked_by"], RANKED_BY_SOURCE_ORDER)
        self.assertEqual(result["scored_count"], 0)
        self.assertEqual([item["ref_id"] for item in result["items"]], ["a", "b", "c"])

    def test_missing_thumbnail_does_not_outrank_full_visual_match(self):
        """썸네일을 받지 못한 항목이 제목 점수만으로 1위가 되던 회귀를 막는다."""
        query = [1.0, 0.0]
        strong_thumb = [1.0, 0.0]
        stub = StubEmbeddings({
            "query": query,
            "titles": {"title: broken": [1.0, 0.0], "title: full": [0.6, 0.8]},
            "thumbs": {"https://t/full.jpg": strong_thumb, "https://t/broken.jpg": None},
        })
        ranker = ReferenceRanker(stub)
        items = [
            candidate("broken", "broken", "https://t/broken.jpg", rank=0),
            candidate("full", "full", "https://t/full.jpg", rank=1),
        ]
        result = ranker.rank(items, query_text="q", limit=10)
        self.assertEqual(result["ranked_by"], RANKED_BY_EMBEDDING)
        self.assertEqual(result["items"][0]["ref_id"], "full")
        self.assertGreater(result["items"][0]["match_score"], result["items"][1]["match_score"])

    def test_visual_rerank_is_limited_to_a_shortlist(self):
        query = [1.0, 0.0]
        titles = {}
        thumbs = {}
        items = []
        for index in range(VISUAL_RERANK_LIMIT + 10):
            name = f"item{index}"
            titles[f"title: {name}"] = [1.0 - index * 0.01, index * 0.01]
            thumbs[f"https://t/{name}.jpg"] = [1.0, 0.0]
            items.append(candidate(name, name, f"https://t/{name}.jpg", rank=index))

        stub = StubEmbeddings({"query": query, "titles": titles, "thumbs": thumbs})
        ReferenceRanker(stub).rank(items, query_text="q", limit=10)
        self.assertEqual(len(stub.embedded_image_urls), VISUAL_RERANK_LIMIT)

    def test_image_only_input_ranks_by_visual_similarity(self):
        stub = StubEmbeddings({
            "input_image": [1.0, 0.0],
            "titles": {"title: near": [0.0, 1.0], "title: far": [0.0, 1.0]},
            "thumbs": {"https://t/near.jpg": [0.99, 0.14], "https://t/far.jpg": [0.0, 1.0]},
        })
        ranker = ReferenceRanker(stub)
        items = [
            candidate("far", "far", "https://t/far.jpg", rank=0),
            candidate("near", "near", "https://t/near.jpg", rank=1),
        ]
        result = ranker.rank(items, query_text="", image_bytes=b"image", limit=10)
        self.assertEqual(result["ranked_by"], RANKED_BY_EMBEDDING)
        self.assertEqual(result["items"][0]["ref_id"], "near")

    def test_keyed_sources_are_skipped_without_credentials(self):
        plan = self.service.available_sources(youtube_key="", pexels_key="")
        self.assertEqual(plan["active"], ["openverse", "wikimedia"])
        reasons = {entry["source"] for entry in plan["skipped"]}
        self.assertEqual(reasons, {"youtube", "pexels"})

        keyed = self.service.available_sources(youtube_key="k", pexels_key="k")
        self.assertIn("youtube", keyed["active"])
        self.assertIn("pexels", keyed["active"])

    def test_openverse_results_expose_outlink_and_license(self):
        with patch.object(ReferenceService, "_get_json", return_value=OPENVERSE_PAYLOAD):
            items = self.service._search_openverse("neon")
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["kind"], "image")
        self.assertEqual(item["link"], "https://flickr.com/photos/1")
        self.assertEqual(item["thumbnail"], "https://api.openverse.org/v1/images/abc/thumb/")
        self.assertEqual(item["license"], "CC BY-NC 2.0")

    def test_cc_license_label_is_not_double_prefixed(self):
        self.assertEqual(ReferenceService._format_cc_license("cc0", "1.0"), "CC0 1.0")
        self.assertEqual(ReferenceService._format_cc_license("by-sa", "4.0"), "CC BY-SA 4.0")
        self.assertEqual(ReferenceService._format_cc_license("pdm", "1.0"), "Public Domain Mark")
        self.assertEqual(ReferenceService._format_cc_license("", ""), "")

    def test_youtube_results_link_to_watch_page(self):
        with patch.object(ReferenceService, "_get_json", return_value=YOUTUBE_PAYLOAD):
            items = self.service._search_youtube("cyberpunk", "key")
        self.assertEqual(items[0]["kind"], "video")
        self.assertEqual(items[0]["link"], "https://www.youtube.com/watch?v=XYZ123")
        self.assertEqual(items[0]["thumbnail"], "https://i.ytimg.com/vi/XYZ123/hq.jpg")

    def test_search_deduplicates_and_keeps_requested_kinds(self):
        duplicate = dict(OPENVERSE_PAYLOAD)
        with patch.object(ReferenceService, "_get_json", return_value=duplicate):
            result = ReferenceService(sources="openverse").search("neon", kinds=["image"], limit=10)
        self.assertEqual(result["total"], 1)
        self.assertTrue(all(item["kind"] == "image" for item in result["items"]))

    def test_search_skips_image_only_source_for_video_request(self):
        with patch.object(ReferenceService, "_get_json", return_value=OPENVERSE_PAYLOAD) as mocked:
            result = ReferenceService(sources="openverse").search("neon", kinds=["video"], limit=10)
        self.assertEqual(result["items"], [])
        mocked.assert_not_called()

    def test_api_reference_requires_query_or_image(self):
        response = self.client.post("/api/reference", json={})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["status"], "error")

    def test_api_reference_returns_ranked_payload(self):
        fake_search = {
            "query": "neon",
            "youtube_query": "neon",
            "items": [candidate("a", "Neon City", "https://t/a.jpg")],
            "total": 1,
            "sources_used": ["Openverse (CC 라이선스 이미지)"],
            "sources_skipped": [],
            "errors": [],
        }
        with patch("app.reference_service.search", return_value=fake_search):
            response = self.client.post("/api/reference", json={"query": "neon", "kinds": ["image"]})

        self.assertEqual(response.status_code, 200)
        data = response.get_json()["data"]
        self.assertEqual(data["query"], "neon")
        self.assertIn(data["ranked_by"], (RANKED_BY_EMBEDDING, RANKED_BY_SOURCE_ORDER))
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["link"], "https://example.com/a")
        self.assertFalse(data["used_image_input"])

    def test_api_health_reports_embedding_and_reference_sources(self):
        data = self.client.get('/api/health').get_json()
        self.assertIn('reference', data['capabilities'])
        self.assertNotIn('usage_budget', data)
        self.assertNotIn('embedding', data)


if __name__ == "__main__":
    unittest.main()
