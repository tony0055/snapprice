import html
import hashlib
import os
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import requests

KIND_IMAGE = "image"
KIND_VIDEO = "video"

SOURCE_OPENVERSE = "openverse"
SOURCE_WIKIMEDIA = "wikimedia"
SOURCE_YOUTUBE = "youtube"
SOURCE_PEXELS = "pexels"

KEYLESS_SOURCES = (SOURCE_OPENVERSE, SOURCE_WIKIMEDIA)
KEYED_SOURCES = (SOURCE_YOUTUBE, SOURCE_PEXELS)


class ReferenceService:

    OPENVERSE_URL = "https://api.openverse.org/v1/images/"
    WIKIMEDIA_URL = "https://commons.wikimedia.org/w/api.php"
    YOUTUBE_URL = "https://www.googleapis.com/youtube/v3/search"
    PEXELS_PHOTO_URL = "https://api.pexels.com/v1/search"
    PEXELS_VIDEO_URL = "https://api.pexels.com/videos/search"

    SOURCE_LABELS = {
        SOURCE_OPENVERSE: "Openverse (CC 라이선스 이미지)",
        SOURCE_WIKIMEDIA: "Wikimedia Commons",
        SOURCE_YOUTUBE: "YouTube Data API v3",
        SOURCE_PEXELS: "Pexels",
    }

    CACHE_TTL_SECONDS = 180
    CACHE_MAX_ENTRIES = 256
    MIN_REQUEST_INTERVAL_SECONDS = 0.4
    REQUEST_TIMEOUT_SECONDS = 8.0
    PER_SOURCE_LIMIT = 20

    DEFAULT_HEADERS = {
        "User-Agent": "SnapPrice/4.0 (school project; reference search; contact via repo)",
        "Accept": "application/json",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
    }

    def __init__(self, sources: Optional[str] = None):
        self.session = requests.Session()
        self.session.headers.update(self.DEFAULT_HEADERS)
        self.enabled_sources = self._resolve_sources(sources)
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._cache_lock = threading.Lock()
        self._throttle_lock = threading.Lock()
        self._last_request_at = 0.0

    def _resolve_sources(self, sources: Optional[str]) -> Set[str]:
        raw = sources if sources is not None else os.environ.get(
            "SNAPPRICE_REF_SOURCES", "openverse,wikimedia,youtube,pexels"
        )
        resolved = {token.strip().lower() for token in raw.split(",") if token.strip()}
        return resolved or set(KEYLESS_SOURCES)

    def _throttle(self) -> None:
        with self._throttle_lock:
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < self.MIN_REQUEST_INTERVAL_SECONDS:
                time.sleep(self.MIN_REQUEST_INTERVAL_SECONDS - elapsed)
            self._last_request_at = time.monotonic()

    def _cache_get(self, key: str) -> Optional[Dict[str, Any]]:
        with self._cache_lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            stored_at, payload = entry
            if time.monotonic() - stored_at > self.CACHE_TTL_SECONDS:
                self._cache.pop(key, None)
                return None
            return payload

    def _cache_put(self, key: str, payload: Dict[str, Any]) -> None:
        with self._cache_lock:
            if len(self._cache) >= self.CACHE_MAX_ENTRIES:
                oldest = min(self._cache, key=lambda k: self._cache[k][0])
                self._cache.pop(oldest, None)
            self._cache[key] = (time.monotonic(), payload)

    def available_sources(self, youtube_key: str = "", pexels_key: str = "") -> Dict[str, Any]:
        active = []
        skipped = []
        for name in (*KEYLESS_SOURCES, *KEYED_SOURCES):
            if name not in self.enabled_sources:
                continue
            if name == SOURCE_YOUTUBE and not youtube_key:
                skipped.append({"source": name, "reason": "YouTube API 키 없음"})
                continue
            if name == SOURCE_PEXELS and not pexels_key:
                skipped.append({"source": name, "reason": "Pexels API 키 없음"})
                continue
            active.append(name)
        return {"active": active, "skipped": skipped}

    def search(
        self,
        query: str,
        kinds: Sequence[str] = (KIND_IMAGE, KIND_VIDEO),
        limit: int = 24,
        youtube_key: str = "",
        pexels_key: str = "",
        youtube_query: str = "",
    ) -> Dict[str, Any]:
        query_clean = (query or "").strip()
        youtube_query_clean = (youtube_query or "").strip() or query_clean
        wanted = {k for k in kinds if k in (KIND_IMAGE, KIND_VIDEO)} or {KIND_IMAGE, KIND_VIDEO}

        if not query_clean:
            return {
                "query": "",
                "items": [],
                "total": 0,
                "sources_used": [],
                "sources_skipped": [],
                "errors": [],
            }

        cache_key = "|".join([
            query_clean,
            ",".join(sorted(wanted)),
            str(limit),
            youtube_query_clean,
            hashlib.sha256(youtube_key.encode()).hexdigest(),
            hashlib.sha256(pexels_key.encode()).hexdigest(),
        ])
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        plan = self.available_sources(youtube_key=youtube_key, pexels_key=pexels_key)
        collected: List[Dict[str, Any]] = []
        used: List[str] = []
        errors: List[Dict[str, str]] = []

        fetchers = {
            SOURCE_OPENVERSE: lambda: self._search_openverse(query_clean),
            SOURCE_WIKIMEDIA: lambda: self._search_wikimedia(query_clean, wanted),
            SOURCE_YOUTUBE: lambda: self._search_youtube(youtube_query_clean, youtube_key),
            SOURCE_PEXELS: lambda: self._search_pexels(query_clean, wanted, pexels_key),
        }

        for name in plan["active"]:
            if name == SOURCE_OPENVERSE and KIND_IMAGE not in wanted:
                continue
            if name == SOURCE_YOUTUBE and KIND_VIDEO not in wanted:
                continue
            try:
                items = fetchers[name]()
            except Exception as error:
                errors.append({"source": name, "message": "제공자에 연결할 수 없거나 응답을 처리하지 못했습니다."})
                continue
            items = [item for item in items if item["kind"] in wanted]
            if items:
                used.append(name)
                collected.extend(items)

        deduped = self._dedupe(collected)
        payload = {
            "query": query_clean,
            "youtube_query": youtube_query_clean,
            "items": deduped[: max(limit, 1) * 3],
            "total": len(deduped),
            "sources_used": [self.SOURCE_LABELS.get(name, name) for name in used],
            "sources_skipped": plan["skipped"],
            "errors": errors,
            "collected_at": time.time(),
        }
        self._cache_put(cache_key, payload)
        return payload

    def _dedupe(self, items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen: Set[str] = set()
        ordered: List[Dict[str, Any]] = []
        for item in items:
            marker = (item.get("link") or item.get("thumbnail") or "").strip().lower()
            if not marker or marker in seen:
                continue
            seen.add(marker)
            ordered.append(item)
        return ordered

    def _get_json(self, url: str, params: Dict[str, Any], headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        self._throttle()
        response = None
        try:
            response = self.session.get(
                url, params=params, headers=headers,
                timeout=self.REQUEST_TIMEOUT_SECONDS, allow_redirects=False,
            )
            if response.status_code != 200:
                raise RuntimeError(f"Reference provider HTTP {response.status_code}")
            return response.json()
        except requests.RequestException:
            raise RuntimeError("레퍼런스 제공자에 연결할 수 없습니다.") from None
        finally:
            if response is not None:
                response.close()

    @staticmethod
    def _format_cc_license(code: Any, version: Any) -> str:
        label = str(code or "").strip().upper()
        if not label:
            return ""
        if label == "PDM":
            return "Public Domain Mark"
        prefix = "" if label.startswith("CC") else "CC "
        return f"{prefix}{label} {str(version or '').strip()}".strip()

    @staticmethod
    def _clean_text(value: Any, fallback: str = "") -> str:
        text = html.unescape(re.sub(r"<[^>]+>", "", str(value or ""))).strip()
        return re.sub(r"\s+", " ", text) or fallback

    def _search_openverse(self, query: str) -> List[Dict[str, Any]]:
        data = self._get_json(
            self.OPENVERSE_URL,
            {"q": query, "page_size": self.PER_SOURCE_LIMIT, "mature": "false"},
        )
        items = []
        for rank, raw in enumerate(data.get("results", [])):
            thumbnail = (raw.get("thumbnail") or raw.get("url") or "").strip()
            landing = (raw.get("foreign_landing_url") or raw.get("url") or "").strip()
            if not thumbnail or not landing:
                continue
            license_label = self._format_cc_license(raw.get("license"), raw.get("license_version"))
            items.append({
                "ref_id": f"ov-{raw.get('id', rank)}",
                "kind": KIND_IMAGE,
                "title": self._clean_text(raw.get("title"), "제목 없는 이미지"),
                "thumbnail": thumbnail,
                "link": landing,
                "source": self.SOURCE_LABELS[SOURCE_OPENVERSE],
                "source_key": SOURCE_OPENVERSE,
                "provider": self._clean_text(raw.get("provider")),
                "creator": self._clean_text(raw.get("creator")),
                "license": license_label,
                "license_url": raw.get("license_url") or "",
                "width": int(raw.get("width") or 0),
                "height": int(raw.get("height") or 0),
                "duration_seconds": 0,
                "source_rank": rank,
            })
        return items

    def _search_wikimedia(self, query: str, wanted: Set[str]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        searches = []
        if KIND_IMAGE in wanted:
            searches.append((KIND_IMAGE, f"{query} filetype:bitmap"))
        if KIND_VIDEO in wanted:
            searches.append((KIND_VIDEO, f"{query} filetype:video"))

        for kind, search_term in searches:
            data = self._get_json(
                self.WIKIMEDIA_URL,
                {
                    "action": "query",
                    "format": "json",
                    "generator": "search",
                    "gsrsearch": search_term,
                    "gsrnamespace": 6,
                    "gsrlimit": self.PER_SOURCE_LIMIT,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size|extmetadata",
                    "iiurlwidth": 400,
                },
            )
            pages = (data.get("query") or {}).get("pages") or {}
            for rank, page in enumerate(pages.values()):
                info_list = page.get("imageinfo") or []
                if not info_list:
                    continue
                info = info_list[0]
                thumbnail = (info.get("thumburl") or "").strip()
                if not thumbnail:
                    continue
                page_title = page.get("title") or ""
                metadata = info.get("extmetadata") or {}
                items.append({
                    "ref_id": f"wm-{page.get('pageid', rank)}",
                    "kind": kind,
                    "title": self._clean_text(page_title.replace("File:", ""), "Commons 파일"),
                    "thumbnail": thumbnail,
                    "link": "https://commons.wikimedia.org/wiki/"
                            + urllib.parse.quote(page_title.replace(" ", "_")),
                    "source": self.SOURCE_LABELS[SOURCE_WIKIMEDIA],
                    "source_key": SOURCE_WIKIMEDIA,
                    "provider": "Wikimedia Commons",
                    "creator": self._clean_text((metadata.get("Artist") or {}).get("value")),
                    "license": self._clean_text((metadata.get("LicenseShortName") or {}).get("value")),
                    "license_url": self._clean_text((metadata.get("LicenseUrl") or {}).get("value")),
                    "width": int(info.get("width") or 0),
                    "height": int(info.get("height") or 0),
                    "duration_seconds": 0,
                    "source_rank": rank,
                })
        return items

    def _search_youtube(self, query: str, api_key: str) -> List[Dict[str, Any]]:
        data = self._get_json(
            self.YOUTUBE_URL,
            {
                "part": "snippet",
                "type": "video",
                "q": query,
                "maxResults": min(self.PER_SOURCE_LIMIT, 25),
                "safeSearch": "moderate",
                "key": api_key,
            },
        )
        items = []
        for rank, raw in enumerate(data.get("items", [])):
            video_id = ((raw.get("id") or {}).get("videoId") or "").strip()
            snippet = raw.get("snippet") or {}
            if not video_id:
                continue
            thumbnails = snippet.get("thumbnails") or {}
            best = thumbnails.get("high") or thumbnails.get("medium") or thumbnails.get("default") or {}
            items.append({
                "ref_id": f"yt-{video_id}",
                "kind": KIND_VIDEO,
                "title": self._clean_text(snippet.get("title"), "제목 없는 영상"),
                "thumbnail": (best.get("url") or "").strip(),
                "link": f"https://www.youtube.com/watch?v={video_id}",
                "source": self.SOURCE_LABELS[SOURCE_YOUTUBE],
                "source_key": SOURCE_YOUTUBE,
                "provider": "YouTube",
                "creator": self._clean_text(snippet.get("channelTitle")),
                "license": "YouTube 약관 (링크로만 연결)",
                "license_url": "https://www.youtube.com/t/terms",
                "width": int(best.get("width") or 0),
                "height": int(best.get("height") or 0),
                "duration_seconds": 0,
                "published_at": snippet.get("publishedAt") or "",
                "description": self._clean_text(snippet.get("description")),
                "source_rank": rank,
            })
        return items

    def _search_pexels(self, query: str, wanted: Set[str], api_key: str) -> List[Dict[str, Any]]:
        headers = {"Authorization": api_key}
        items: List[Dict[str, Any]] = []

        if KIND_IMAGE in wanted:
            data = self._get_json(
                self.PEXELS_PHOTO_URL,
                {"query": query, "per_page": self.PER_SOURCE_LIMIT},
                headers=headers,
            )
            for rank, raw in enumerate(data.get("photos", [])):
                source = raw.get("src") or {}
                items.append({
                    "ref_id": f"px-img-{raw.get('id', rank)}",
                    "kind": KIND_IMAGE,
                    "title": self._clean_text(raw.get("alt"), "Pexels 이미지"),
                    "thumbnail": (source.get("medium") or source.get("small") or "").strip(),
                    "link": (raw.get("url") or "").strip(),
                    "source": self.SOURCE_LABELS[SOURCE_PEXELS],
                    "source_key": SOURCE_PEXELS,
                    "provider": "Pexels",
                    "creator": self._clean_text(raw.get("photographer")),
                    "license": "Pexels License (상업적 이용 가능)",
                    "license_url": "https://www.pexels.com/license/",
                    "width": int(raw.get("width") or 0),
                    "height": int(raw.get("height") or 0),
                    "duration_seconds": 0,
                    "source_rank": rank,
                })

        if KIND_VIDEO in wanted:
            data = self._get_json(
                self.PEXELS_VIDEO_URL,
                {"query": query, "per_page": self.PER_SOURCE_LIMIT},
                headers=headers,
            )
            for rank, raw in enumerate(data.get("videos", [])):
                user = raw.get("user") or {}
                items.append({
                    "ref_id": f"px-vid-{raw.get('id', rank)}",
                    "kind": KIND_VIDEO,
                    "title": self._clean_text(raw.get("alt") or user.get("name"), "Pexels 영상"),
                    "thumbnail": (raw.get("image") or "").strip(),
                    "link": (raw.get("url") or "").strip(),
                    "source": self.SOURCE_LABELS[SOURCE_PEXELS],
                    "source_key": SOURCE_PEXELS,
                    "provider": "Pexels",
                    "creator": self._clean_text(user.get("name")),
                    "license": "Pexels License (상업적 이용 가능)",
                    "license_url": "https://www.pexels.com/license/",
                    "width": int(raw.get("width") or 0),
                    "height": int(raw.get("height") or 0),
                    "duration_seconds": int(raw.get("duration") or 0),
                    "source_rank": rank,
                })

        return items
