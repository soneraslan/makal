"""
Embedding Sağlayıcısı - Tembel (lazy) ve yedekli.

Neden yedekli? `sentence-transformers` bazı ortamlarda (uyumsuz
huggingface-hub sürümü, indirilememiş model, offline makine) import
edilemez. Bu durumda uygulamanın hiç açılmaması yerine, bağımlılıksız ve
deterministik bir hashing embedder'a düşülür. Böylece RAG katmanı her
koşulda çalışır; semantik kalite düşse de sistem kırılmaz.
"""
import hashlib
import math
import re
from typing import Dict, List, Optional, Tuple

import httpx

from config import settings

DEFAULT_DIM = 384  # all-MiniLM-L6-v2 ile aynı boyut (boyut uyuşmazlığını önler)

_TOKEN_RE = re.compile(r"[\wçğıöşüÇĞİÖŞÜ]+", re.UNICODE)


class HashingEmbedder:
    """
    Bağımlılıksız, deterministik embedding.

    Kelimeler ve karakter üçlüleri (3-gram) sabit boyutlu bir vektöre
    hashlanır ve L2 normalleştirilir. Anlamsal değil sözcüksel benzerlik
    yakalar; çevrimdışı yedek olarak tasarlanmıştır.
    """

    def __init__(self, dim: int = DEFAULT_DIM):
        self.dim = dim

    def encode(self, texts, batch_size: int = 32) -> List[List[float]]:
        if isinstance(texts, str):
            texts = [texts]
        return [self._encode_one(t) for t in texts]

    def get_sentence_embedding_dimension(self) -> int:
        return self.dim

    def _tokens(self, text: str) -> List[str]:
        lowered = (text or "").lower()
        words = _TOKEN_RE.findall(lowered)
        tokens = list(words)
        joined = " ".join(words)
        tokens.extend(joined[i:i + 3] for i in range(max(0, len(joined) - 2)))
        return tokens

    def _encode_one(self, text: str) -> List[float]:
        vector = [0.0] * self.dim
        for token in self._tokens(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


class SentenceTransformerEmbedder:
    """Gerçek semantik embedding (lazy import; model diskte yoksa hata verir)."""

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # lazy import

        self.model_name = model_name
        self.model = SentenceTransformer(model_name)
        self.dim = self.model.get_sentence_embedding_dimension()

    def encode(self, texts, batch_size: int = 32) -> List[List[float]]:
        if isinstance(texts, str):
            texts = [texts]
        vectors = self.model.encode(texts, batch_size=batch_size, show_progress_bar=False)
        return vectors.tolist()

    def get_sentence_embedding_dimension(self) -> int:
        return self.dim


class OllamaEmbedder:
    """Ollama'nın yerel embedding API'sini kullanan sağlayıcı."""

    def __init__(self, model_name: str, base_url: str):
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")

    def encode(self, texts, batch_size: int = 32) -> List[List[float]]:
        if isinstance(texts, str):
            texts = [texts]
        texts = list(texts)
        if not texts:
            return []

        with httpx.Client(timeout=120.0) as client:
            response = client.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model_name, "input": texts},
            )
            response.raise_for_status()
            embeddings = response.json().get("embeddings")

        if not embeddings or len(embeddings) != len(texts):
            raise RuntimeError("Ollama embedding API geçerli bir sonuç döndürmedi")
        return embeddings

    def get_sentence_embedding_dimension(self) -> int:
        return len(self.encode(["embedding boyutu"])[0])


_CACHE: Dict[Tuple[str, str], Tuple[object, str]] = {}
_WARNED = {"fallback": False}


def get_embedder(
    model_name: Optional[str] = None,
    backend: Optional[str] = None,
) -> Tuple[object, str]:
    """
    Embedder örneğini (ve kullanılan arka uç adını) döndürür.
    Aynı (model, arka uç) ikilisi için tekrar model yüklenmez.

    Returns:
        (embedder, backend_name)
    """
    model_name = model_name or settings.EMBEDDING_MODEL
    backend = (backend or settings.EMBEDDER_BACKEND or "auto").lower()
    key = (model_name, backend)

    if key in _CACHE:
        return _CACHE[key]

    result: Optional[Tuple[object, str]] = None

    if backend in ("auto", "ollama"):
        try:
            result = (OllamaEmbedder(model_name, settings.OLLAMA_BASE_URL), "ollama")
            result[0].encode(["ollama bağlantı testi"])
        except Exception as exc:
            if backend == "ollama":
                print(f"[Embedder] Ollama kullanılamadı ({exc}); hashing yedeğine geçiliyor.")

    if result is None and backend in ("auto", "sentence-transformers", "st"):
        try:
            result = (SentenceTransformerEmbedder(model_name), "sentence-transformers")
        except Exception as exc:
            if not _WARNED["fallback"]:
                print(f"[Embedder] sentence-transformers kullanılamadı ({exc}); "
                      f"hashing yedeğine geçiliyor.")
                _WARNED["fallback"] = True

    if result is None:
        if backend not in ("auto", "hashing", "sentence-transformers", "st"):
            print(f"[Embedder] Bilinmeyen arka uç '{backend}'; hashing kullanılıyor.")
        result = (HashingEmbedder(), "hashing")

    _CACHE[key] = result
    return result


def embed_texts(texts, model_name: Optional[str] = None) -> List[List[float]]:
    """Metinleri vektöre çevirir (aktif embedding arka ucunu kullanır)."""
    embedder, _ = get_embedder(model_name)
    return embedder.encode(texts)


def embedder_info(model_name: Optional[str] = None) -> Dict:
    """Arayüzde göstermek için aktif embedding bilgisi."""
    embedder, backend = get_embedder(model_name)
    return {
        "backend": backend,
        "model": getattr(embedder, "model_name", "hashing-blake2b"),
        "dimension": embedder.get_sentence_embedding_dimension(),
        "semantic": backend == "sentence-transformers",
    }