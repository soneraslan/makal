"""
Retriever - Sorgu işleme, iki aşamalı getirim ve MMR çeşitlendirme.

Hafıza dostu çalışma biçimi:
  1. Aşama: kasanın hafif indeksi (`vault.context_index`) üzerinden ilgili
     kaynaklar seçilir (yalnızca başlık/etiket/özet okunur).
  2. Aşama: yalnızca seçilen kaynakların parçaları vektör DB'den çekilir.
Böylece yüzlerce kaynaklı kasalarda bile bellek kullanımı düşük kalır.
"""
import math
import re
from typing import Dict, List, Optional

from config import settings
from backend.projects.vault import vault_manager
from backend.rag.embedder import get_embedder
from backend.rag.vector_store import vector_store

_WORD_RE = re.compile(r"[\wçğıöşüÇĞİÖŞÜ]{3,}")


def _tokens(text: str) -> set:
    return {w.lower() for w in _WORD_RE.findall(text or "")}


def _cosine(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class Retriever:
    """Kullanıcı sorgusuna göre ilgili kaynak parçalarını toplar."""

    def __init__(self):
        self.top_k = settings.TOP_K

    # ─── Tek Aşamalı Getirim ──────────────────────────────────────────
    def retrieve(
        self,
        query: str,
        top_k: Optional[int] = None,
        filter_metadata: Optional[Dict] = None,
        project_id: Optional[str] = None,
        diversify: bool = True,
    ) -> List[Dict]:
        """
        Sorgu için en ilgili parçaları getirir.

        Args:
            query: Arama sorgusu
            top_k: Döndürülecek parça sayısı
            filter_metadata: metadata filtresi (örn. {"citekey": {"$in": [...]}})
            project_id: Kasa kimliği (verilmezse varsayılan kasa)
            diversify: MMR ile benzer parçaları seyrelt
        """
        top_k = top_k or self.top_k
        pool_size = top_k * 3 if diversify else top_k

        chunks = vector_store.search(
            query, top_k=pool_size, project_id=project_id, where=filter_metadata,
        )

        # Mesafe eşiği: çok ilgisiz sonuçları ele
        filtered = [c for c in chunks if c.get("distance", 1.0) < 0.8]
        candidates = filtered if filtered else chunks[: max(1, top_k)]

        if diversify and len(candidates) > top_k:
            candidates = self._mmr(query, candidates, top_k)

        return candidates[:top_k]

    # ─── İki Aşamalı Getirim (Önerilen) ───────────────────────────────
    def retrieve_index_first(
        self,
        query: str,
        project_id: Optional[str] = None,
        source_limit: int = 4,
        chunks_per_source: int = 3,
        top_k: Optional[int] = None,
    ) -> List[Dict]:
        """
        Önce hafif indeksten ilgili kaynakları seçer, sonra yalnızca o
        kaynakların parçalarını çeker.
        """
        top_k = top_k or self.top_k

        try:
            index = vault_manager.context_index(project_id)
        except Exception as e:
            print(f"[Retriever] Kasa indeksi okunamadı: {e}")
            index = []

        if not index:
            return self.retrieve(query, top_k=top_k, project_id=project_id)

        query_tokens = _tokens(query)
        scored = []
        for item in index:
            haystack = " ".join([
                item.get("title", ""),
                item.get("summary", ""),
                " ".join(item.get("tags") or []),
                item.get("journal", ""),
            ])
            overlap = len(query_tokens & _tokens(haystack))
            score = overlap + (0.5 if overlap and item.get("summary") else 0.0)
            scored.append((score, item["citekey"]))

        scored.sort(key=lambda x: -x[0])
        selected = [ck for score, ck in scored[:source_limit] if score > 0]
        if not selected:
            selected = [item["citekey"] for item in index[:source_limit]]

        per_source = max(1, chunks_per_source)
        total = max(1, min(top_k, per_source * len(selected)))

        chunks = vector_store.search(
            query, top_k=total,
            project_id=project_id,
            where={"citekey": {"$in": selected}},
        )

        if not chunks:
            return self.retrieve(query, top_k=top_k, project_id=project_id)

        filtered = [c for c in chunks if c.get("distance", 1.0) < 0.8] or chunks
        if len(filtered) > top_k:
            filtered = self._mmr(query, filtered, top_k)
        return filtered[:top_k]

    # ─── Çoklu Sorgu ──────────────────────────────────────────────────
    def retrieve_multi_query(
        self,
        queries: List[str],
        top_k_per_query: int = 3,
        project_id: Optional[str] = None,
    ) -> List[Dict]:
        """Birden çok sorgu ile daha geniş bağlam toplar (tekrarları eler)."""
        all_chunks: List[Dict] = []
        seen = set()

        for query in queries:
            for chunk in self.retrieve(query, top_k=top_k_per_query,
                                       project_id=project_id, diversify=False):
                key = (chunk.get("metadata", {}).get("citekey"), chunk["text"][:120])
                if key not in seen:
                    seen.add(key)
                    all_chunks.append(chunk)

        all_chunks.sort(key=lambda c: c.get("distance", 1.0))
        return all_chunks[: self.top_k * 2]

    # ─── MMR (Çeşitlendirme) ──────────────────────────────────────────
    def _mmr(
        self,
        query: str,
        chunks: List[Dict],
        top_k: int,
        lambda_param: float = 0.65,
    ) -> List[Dict]:
        """Maximal Marginal Relevance ile birbirine çok benzeyen parçaları seyreltir."""
        if len(chunks) <= 1:
            return chunks

        embedder, _backend = get_embedder()
        try:
            vectors = embedder.encode([query] + [c.get("text", "") for c in chunks])
        except Exception:
            return chunks[:top_k]

        query_vec, chunk_vecs = vectors[0], vectors[1:]
        selected: List[int] = []
        remaining = list(range(len(chunks)))

        while remaining and len(selected) < top_k:
            best_idx, best_score = None, None
            for i in remaining:
                relevance = _cosine(query_vec, chunk_vecs[i])
                if selected:
                    redundancy = max(_cosine(chunk_vecs[i], chunk_vecs[j]) for j in selected)
                else:
                    redundancy = 0.0
                score = lambda_param * relevance - (1 - lambda_param) * redundancy
                if best_score is None or score > best_score:
                    best_idx, best_score = i, score
            if best_idx is None:
                break
            selected.append(best_idx)
            remaining.remove(best_idx)

        return [chunks[i] for i in selected]

    # ─── Kaynak Özeti (Arayüz için) ───────────────────────────────────
    def available_sources(self, query: str, project_id: Optional[str] = None) -> List[Dict]:
        """Sorguya göre hangi kaynakların devrede olduğunu gösterir."""
        try:
            index = vault_manager.context_index(project_id)
        except Exception:
            return []
        query_tokens = _tokens(query)
        out = []
        for item in index:
            tokens = _tokens(f"{item.get('title', '')} {item.get('summary', '')}")
            out.append({**item, "match_score": len(query_tokens & tokens)})
        return sorted(out, key=lambda x: -x["match_score"])


# Singleton
retriever = Retriever()
