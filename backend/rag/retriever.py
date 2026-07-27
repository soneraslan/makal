"""
Retriever - Sorgu işleme ve bağlam toplama.
"""
from typing import List, Dict, Optional
from backend.rag.vector_store import vector_store
from config import settings


class Retriever:
    """Kullanıcı sorgusuna göre ilgili kaynak parçalarını toplar."""

    def __init__(self):
        self.top_k = settings.TOP_K

    def retrieve(
        self,
        query: str,
        top_k: Optional[int] = None,
        filter_metadata: Optional[Dict] = None
    ) -> List[Dict]:
        """
        Sorgu için en ilgili chunk'ları getirir.

        Args:
            query: Arama sorgusu
            top_k: Döndürülecek chunk sayısı
            filter_metadata: Metadata filtresi (örn: belirli yazar)
        """
        top_k = top_k or self.top_k
        chunks = vector_store.search(query, top_k=top_k)

        # Mesafe eşiği filtresi (çok ilgisiz sonuçları ele)
        filtered = [c for c in chunks if c.get("distance", 1.0) < 0.8]

        return filtered if filtered else chunks[:3]

    def retrieve_multi_query(
        self,
        queries: List[str],
        top_k_per_query: int = 3
    ) -> List[Dict]:
        """Çoklu sorgu ile daha geniş bağlam toplar."""
        all_chunks = []
        seen_texts = set()

        for q in queries:
            results = vector_store.search(q, top_k=top_k_per_query)
            for chunk in results:
                text_hash = hash(chunk["text"][:100])
                if text_hash not in seen_texts:
                    seen_texts.add(text_hash)
                    all_chunks.append(chunk)

        # Mesafeye göre sırala
        all_chunks.sort(key=lambda x: x.get("distance", 1.0))
        return all_chunks[:self.top_k * 2]


# Singleton
retriever = Retriever()