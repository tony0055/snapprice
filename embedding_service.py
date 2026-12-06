"""
EmbeddingGemma 2 (google/embeddinggemma-2) 멀티모달 임베딩 런타임.

코드에서 읽어낼 수 없고, 어겼을 때 예외 없이 조용히 틀리는 제약 두 가지 (공식 모델 카드):

1. **float16 금지.** 활성값 범위가 fp16 동적 범위를 넘어 NaN 또는 열화된 임베딩이 나온다.
   에러가 발생하지 않아 발견이 어렵다. bfloat16 지원 시 bfloat16, 아니면 float32.

2. **MRL 차원 절단 후 L2 재정규화 필수.** 빠뜨리면 그럴듯한 점수가 나오면서 랭킹만 망가진다.
   직접 자르지 않고 `encode(truncate_dim=, normalize_embeddings=True)`에 위임한다.
   기본값 768을 유지하는 이유는 128차원에서 멀티모달 품질이 크게 떨어지기 때문이다(MMEB 59.01 → 45.65).
"""

import hashlib
import os
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit
from typing import Any, Dict, List, Optional, Sequence

import requests

PROMPT_SEARCH_QUERY = "SearchQuery"
PROMPT_DOCUMENT = "Document"
PROMPT_CLASSIFICATION = "Classification"
PROMPT_SIMILARITY = "SentenceSimilarity"

SUPPORTED_TRUNCATE_DIMS = (128, 256, 512, 768)


class EmbeddingService:

    MODEL_ID = "google/embeddinggemma-2"
    NATIVE_DIM = 768

    IMAGE_FETCH_TIMEOUT = 6.0
    IMAGE_MAX_BYTES = 8 * 1024 * 1024
    IMAGE_FETCH_WORKERS = 16
    IMAGE_MAX_PIXELS = 16_000_000
    IMAGE_HOSTS = frozenset({"api.openverse.org", "upload.wikimedia.org", "images.pexels.com", "i.ytimg.com"})

    CACHE_MAX_ENTRIES = 1024
    DEFAULT_VISION_TOKENS = 70

    def __init__(
        self,
        model_id: Optional[str] = None,
        truncate_dim: Optional[int] = None,
        enabled: Optional[bool] = None,
        vision_tokens: Optional[int] = None,
    ):
        self.model_id = (model_id or os.environ.get("SNAPPRICE_EMBED_MODEL") or self.MODEL_ID).strip()

        if enabled is None:
            raw = os.environ.get("SNAPPRICE_EMBEDDING", "auto").strip().lower()
            self.enabled = raw not in ("0", "off", "false", "no", "disabled")
        else:
            self.enabled = bool(enabled)

        self.truncate_dim = self._resolve_dim(truncate_dim)
        self.vision_tokens = int(vision_tokens or os.environ.get("SNAPPRICE_VISION_TOKENS", self.DEFAULT_VISION_TOKENS))

        self._model = None
        self._model_lock = threading.Lock()
        self._load_attempted = False
        self._background_started = False
        self._unavailable_reason = "" if self.enabled else "SNAPPRICE_EMBEDDING=off 로 비활성화됨"
        self._device = ""
        self._dtype = ""
        self._load_seconds = 0.0

        self._cache: "OrderedDict[str, List[float]]" = OrderedDict()
        self._cache_lock = threading.Lock()

        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": "SnapPrice/4.0 (school project; reference search)",
            "Accept": "image/avif,image/webp,image/jpeg,image/png,*/*;q=0.8",
        })

    def _resolve_dim(self, truncate_dim: Optional[int]) -> int:
        raw = truncate_dim if truncate_dim is not None else os.environ.get("SNAPPRICE_EMBED_DIM", self.NATIVE_DIM)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return self.NATIVE_DIM
        return value if value in SUPPORTED_TRUNCATE_DIMS else self.NATIVE_DIM

    def status_without_loading(self) -> Dict[str, Any]:
        return {
            "available": self._model is not None,
            "enabled": self.enabled,
            "model": self.model_id,
            "dim": self.truncate_dim,
            "device": self._device,
            "dtype": self._dtype,
            "load_seconds": round(self._load_seconds, 2) if self._load_seconds else 0.0,
            "load_attempted": self._load_attempted,
            "loading": self.is_loading(),
            "reason": self._unavailable_reason,
            "engine": (
                f"EmbeddingGemma 2 ({self.model_id}, {self.truncate_dim}d, {self._device}/{self._dtype})"
                if self._model is not None
                else "EmbeddingGemma 2 미적재 (소스 순위로 대체)"
            ),
        }

    def ensure_loaded(self) -> bool:
        return self._ensure_model() is not None

    def start_background_load(self) -> bool:
        with self._model_lock:
            if self._model is not None or not self.enabled or self._load_attempted or self._background_started:
                return False
            self._background_started = True
        threading.Thread(target=self._ensure_model, name="embeddinggemma2-load", daemon=True).start()
        return True

    def is_loading(self) -> bool:
        return self._background_started and self._model is None and not self._unavailable_reason

    def _ensure_model(self):
        if self._model is not None or not self.enabled or self._load_attempted:
            return self._model

        with self._model_lock:
            if self._model is not None or self._load_attempted:
                return self._model
            self._load_attempted = True
            started = time.monotonic()
            try:
                self._model = self._load_model()
                self._load_seconds = time.monotonic() - started
                print(
                    f"[EmbeddingService] ✅ {self.model_id} 적재 완료 "
                    f"({self._device}/{self._dtype}, {self.truncate_dim}d, {self._load_seconds:.1f}s)"
                )
            except ImportError as error:
                self._unavailable_reason = (
                    f"sentence-transformers/torch 미설치 ({error}). "
                    "pip install -U 'sentence-transformers[image]' 로 설치하면 활성화됩니다."
                )
                print(f"[EmbeddingService] ⚠️ {self._unavailable_reason}")
            except Exception as error:
                self._unavailable_reason = "모델 적재 실패; 소스 순위로 표시합니다."
                print(f"[EmbeddingService] ⚠️ {self._unavailable_reason}")
            return self._model

    def _load_model(self):
        import torch
        from sentence_transformers import SentenceTransformer

        if torch.cuda.is_available():
            device = "cuda"
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float32
        elif getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            device = "mps"
            dtype = torch.bfloat16
        else:
            device = "cpu"
            dtype = torch.float32

        self._device = device
        self._dtype = str(dtype).replace("torch.", "")

        model = SentenceTransformer(
            self.model_id,
            device=device,
            model_kwargs={"torch_dtype": dtype},
        )
        self._apply_vision_token_budget(model)
        return model

    def _apply_vision_token_budget(self, model) -> None:
        """
        이미지당 soft token 수를 줄인다. 기본값 280에서 70으로 낮추면 M3 Pro/MPS 기준
        장당 520ms -> 117ms로 줄고(실측), 같은 후보군에서 상위 5건 구성은 유지됐다.
        네 곣을 모두 맞춰야 하고 하나라도 빠지면 토큰 수와 실제 패치 수가 어긋나 전처리가 깨진다.
        """
        budget = self.vision_tokens
        if budget not in range(70, 1121):
            return
        try:
            transformer = model[0]
            processor = transformer.processor
            processor.image_seq_length = budget
            processor.image_processor.image_seq_length = budget
            processor.image_processor.max_soft_tokens = budget
            transformer.auto_model.config.vision_soft_tokens_per_image = budget
        except (AttributeError, IndexError, TypeError) as error:
            print(f"[EmbeddingService] 비전 토큰 예산 적용 생략 ({type(error).__name__}: {error})")

    def _cache_key(self, kind: str, payload: str) -> str:
        digest = hashlib.sha256(payload.encode("utf-8", "replace")).hexdigest()[:32]
        return f"{kind}|{self.model_id}|{self.truncate_dim}|{digest}"

    def _cache_get(self, key: str) -> Optional[List[float]]:
        with self._cache_lock:
            vector = self._cache.get(key)
            if vector is not None:
                self._cache.move_to_end(key)
            return vector

    def _cache_put(self, key: str, vector: List[float]) -> None:
        with self._cache_lock:
            self._cache[key] = vector
            self._cache.move_to_end(key)
            while len(self._cache) > self.CACHE_MAX_ENTRIES:
                self._cache.popitem(last=False)

    def _encode(self, payloads: Sequence[Any]) -> Optional[List[List[float]]]:
        model = self._ensure_model()
        if model is None or not payloads:
            return None
        try:
            vectors = model.encode(
                list(payloads),
                truncate_dim=self.truncate_dim,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return [list(map(float, row)) for row in vectors]
        except Exception as error:
            print(f"[EmbeddingService] 인코딩 실패: {type(error).__name__}: {error}")
            return None

    def embed_texts(
        self,
        texts: Sequence[str],
        prompt_name: str = PROMPT_SEARCH_QUERY,
    ) -> Optional[List[Optional[List[float]]]]:
        if self._ensure_model() is None:
            return None

        results: List[Optional[List[float]]] = [None] * len(texts)
        pending_index: List[int] = []
        pending_text: List[str] = []

        for index, text in enumerate(texts):
            clean = (text or "").strip()
            if not clean:
                continue
            cached = self._cache_get(self._cache_key(f"text:{prompt_name}", clean))
            if cached is not None:
                results[index] = cached
            else:
                pending_index.append(index)
                pending_text.append(clean)

        if pending_text:
            model = self._ensure_model()
            try:
                vectors = model.encode(
                    pending_text,
                    prompt_name=prompt_name,
                    truncate_dim=self.truncate_dim,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                )
            except Exception as error:
                print(f"[EmbeddingService] 텍스트 인코딩 실패: {type(error).__name__}: {error}")
                return None
            for offset, index in enumerate(pending_index):
                vector = [float(x) for x in vectors[offset]]
                results[index] = vector
                self._cache_put(self._cache_key(f"text:{prompt_name}", pending_text[offset]), vector)

        return results

    def embed_query_text(self, text: str) -> Optional[List[float]]:
        batch = self.embed_texts([text], prompt_name=PROMPT_SEARCH_QUERY)
        return batch[0] if batch else None

    def embed_image_bytes(self, data: bytes) -> Optional[List[float]]:
        if self._ensure_model() is None or not data:
            return None
        key = self._cache_key("imgbytes", hashlib.sha256(data).hexdigest())
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        image = self._open_image(data)
        if image is None:
            return None
        vectors = self._encode([{"image": image}])
        if not vectors:
            return None
        self._cache_put(key, vectors[0])
        return vectors[0]

    def embed_image_urls(self, urls: Sequence[str]) -> Optional[List[Optional[List[float]]]]:
        if self._ensure_model() is None:
            return None

        results: List[Optional[List[float]]] = [None] * len(urls)
        to_fetch: List[int] = []

        for index, url in enumerate(urls):
            clean = (url or "").strip()
            if not clean:
                continue
            cached = self._cache_get(self._cache_key("imgurl", clean))
            if cached is not None:
                results[index] = cached
            else:
                to_fetch.append(index)

        if not to_fetch:
            return results

        from concurrent.futures import ThreadPoolExecutor

        workers = min(self.IMAGE_FETCH_WORKERS, len(to_fetch))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fetched = list(pool.map(lambda i: self._fetch_image(urls[i]), to_fetch))

        payloads = []
        payload_index = []
        for index, image in zip(to_fetch, fetched):
            if image is None:
                continue
            payloads.append({"image": image})
            payload_index.append(index)

        if not payloads:
            return results

        vectors = self._encode(payloads)
        if vectors is None:
            return results

        for offset, index in enumerate(payload_index):
            results[index] = vectors[offset]
            self._cache_put(self._cache_key("imgurl", (urls[index] or "").strip()), vectors[offset])

        return results

    @classmethod
    def _allowed_image_url(cls, url: str) -> bool:
        if not isinstance(url, str) or any(ord(c) < 33 or ord(c) == 127 for c in url):
            return False
        try:
            parsed = urlsplit(url)
            return (parsed.scheme == "https" and parsed.hostname in cls.IMAGE_HOSTS
                    and parsed.port in (None, 443) and parsed.username is None and parsed.password is None
                    and not parsed.fragment and "\\" not in url)
        except ValueError:
            return False

    def _fetch_image(self, url: str):
        if not self._allowed_image_url(url):
            return None
        response = None
        try:
            response = self._session.get(url, timeout=self.IMAGE_FETCH_TIMEOUT, stream=True, allow_redirects=False)
            if response.status_code != 200:
                return None
            declared = response.headers.get("Content-Length")
            if declared and (int(declared) < 0 or int(declared) > self.IMAGE_MAX_BYTES):
                return None
            data = response.raw.read(self.IMAGE_MAX_BYTES + 1, decode_content=True)
            if not data or len(data) > self.IMAGE_MAX_BYTES:
                return None
            return self._open_image(data)
        except Exception:
            return None
        finally:
            if response is not None:
                response.close()

    def _open_image(self, data: bytes):
        if not data or len(data) > self.IMAGE_MAX_BYTES:
            return None
        image = None
        try:
            import io
            from PIL import Image
            image = Image.open(io.BytesIO(data))
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > self.IMAGE_MAX_PIXELS:
                return None
            image.load()
            return image.convert("RGB")
        except Exception:
            return None
        finally:
            if image is not None:
                image.close()

    @staticmethod
    def cosine_or_zero(left: Optional[Sequence[float]], right: Optional[Sequence[float]]) -> float:
        if not left or not right or len(left) != len(right):
            return 0.0
        dot = 0.0
        left_norm = 0.0
        right_norm = 0.0
        for a, b in zip(left, right):
            dot += a * b
            left_norm += a * a
            right_norm += b * b
        if left_norm <= 0.0 or right_norm <= 0.0:
            return 0.0
        return dot / ((left_norm ** 0.5) * (right_norm ** 0.5))
