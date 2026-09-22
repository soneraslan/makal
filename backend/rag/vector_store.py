"""
Vektör Veritabanı - Proje (kasa) bazlı ChromaDB deposu.

Her makale kendi koleksiyonunda (`proj_<id>`) ve kendi klasöründe tutulur.
Aynı anda en fazla `MAX_OPEN_VECTOR_DBS` kasa açık kalır (LRU); kasalar
kapatılınca bellek serbest bırakılır. Böylece 150+ kaynaklı arşivlerde
bellek şişmesi yaşanmaz.
"""
import json
import os
from collections import OrderedDict
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import chromadb
from chromadb.config import Settings as ChromaSettings

from config import settings
from backend.projects.project_store import project_store
from backend.rag.embedder import get_embedder


class VectorStore:
    """ChromaDB tabanlı, kasa bazlı yerel vektör deposu."""

    def __init__(self, store=None):
        self.store = store or project_store
        self._open: "OrderedDict[str, Tuple[object, object]]" = OrderedDict()
        self._max_open = max(1, settings.MAX_OPEN_VECTOR_DBS)

    # ─── Kasa Kimliği Çözümleme ───────────────────────────────────────
    def resolve_project(self, project_id: Optional[str] = None) -> str:
        """Kasa kimliğini çözer; süreç genelinde etkin kasa tutmaz."""
        pid = self.store._safe_id(project_id or settings.DEFAULT_PROJECT_ID)
        self.store.ensure_project(pid)
        return pid

    def use_project(self, project_id: str) -> str:
        """Eski çağrılar için uyumluluk takma adı; global durum değiştirmez."""
        return self.resolve_project(project_id)

    def active_project(self) -> str:
        """Eski API yanıtları için varsayılan kasa kimliği."""
        return self.store._safe_id(settings.DEFAULT_PROJECT_ID)

    def collection_name(self, project_id: Optional[str] = None) -> str:
        return f"proj_{self.store._safe_id(project_id or settings.DEFAULT_PROJECT_ID)}"

    def db_path(self, project_id: Optional[str] = None) -> str:
        path = self.store.sub_path(project_id or settings.DEFAULT_PROJECT_ID, "vectordb")
        os.makedirs(path, exist_ok=True)
        return path

    def manifest_path(self, project_id: Optional[str] = None) -> str:
        return os.path.join(self.db_path(project_id), "index-manifest.json")

    def mark_indexed(self, project_id: Optional[str] = None) -> Dict:
        """Persist the embedding/index contract used for the current vectors."""
        pid = self.store._safe_id(project_id or settings.DEFAULT_PROJECT_ID)
        embedder, backend = get_embedder()
        previous = {}
        try:
            with open(self.manifest_path(pid), "r", encoding="utf-8") as file:
                previous = json.load(file)
        except (OSError, json.JSONDecodeError):
            pass
        manifest = {
            "schema_version": 2,
            "index_version": int(previous.get("index_version", 0)) + 1,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "project_id": pid,
            "embedder": backend,
            "model": getattr(embedder, "model_name", "hashing-blake2b"),
            "dimension": embedder.get_sentence_embedding_dimension(),
        }
        with open(self.manifest_path(pid), "w", encoding="utf-8") as file:
            json.dump(manifest, file, ensure_ascii=False, indent=2)
        return manifest

    # ─── Bağlantı Havuzu (LRU) ────────────────────────────────────────
    def _collection(self, project_id: Optional[str] = None):
        """Kasanın koleksiyonunu döndürür; LRU ile açık kasa sayısını sınırlar."""
        pid = self.store._safe_id(project_id or settings.DEFAULT_PROJECT_ID)

        cached = self._open.get(pid)
        if cached is not None:
            self._open.move_to_end(pid)
            return cached[1]

        client = chromadb.PersistentClient(
            path=self.db_path(pid),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        collection = client.get_or_create_collection(
            name=self.collection_name(pid),
            metadata={"hnsw:space": "cosine"},
        )
        self._open[pid] = (client, collection)
        self._evict()
        return collection

    def _evict(self) -> None:
        """LRU sınırını aşan kasaları kapatır (bellek serbest bırakma)."""
        while len(self._open) > self._max_open:
            pid, (client, _collection) = self._open.popitem(last=False)
            self._close_client(client)
            print(f"[VectorStore] Kasa kapatıldı (LRU): {pid}")

    @staticmethod
    def _close_client(client) -> None:
        """
        Chroma istemcisini serbest bırakır.

        DİKKAT: `client.reset()` ÇAĞRILMAZ - o metot veritabanındaki tüm
        koleksiyonları siler. `_system.stop()` de çağrılmaz: Chroma 0.5 aynı
        yol için Sistem nesnesini süreç içinde paylaştığından, durdurulan bir
        sistem sonraki istemcileri "Component not running" hatasıyla bozar.
        Bu nedenle yalnızca referans bırakılır; Chroma refcount ile temizler.
        """
        closer = getattr(client, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                pass

    def close_project(self, project_id: str) -> bool:
        """Belirli bir kasayı kapatır."""
        pid = self.store._safe_id(project_id)
        cached = self._open.pop(pid, None)
        if cached:
            self._close_client(cached[0])
            return True
        return False

    def close_all(self) -> None:
        """Açık tüm kasaları kapatır."""
        for _pid, (client, _collection) in list(self._open.items()):
            self._close_client(client)
        self._open.clear()

    def open_projects(self) -> List[str]:
        return list(self._open.keys())

    # ─── Metadata Temizliği ───────────────────────────────────────────
    @staticmethod
    def _clean_metadata(metadata: Dict, doc_id: str) -> Dict:
        """Chroma'nın kabul ettiği tiplere indirger (str/int/float/bool)."""
        clean: Dict = {"doc_id": doc_id}
        for key, value in (metadata or {}).items():
            if value is None:
                continue
            if isinstance(value, (int, float, bool)):
                clean[key] = value
            else:
                clean[key] = str(value)[:500]
        return clean

    # ─── Yazma ────────────────────────────────────────────────────────
    def add_documents(
        self,
        chunks: List[Dict],
        doc_id: str,
        project_id: Optional[str] = None,
        batch_size: int = 64,
    ) -> int:
        """Parçaları kasaya ekler (toplu ve düşük bellekli)."""
        if not chunks:
            return 0

        collection = self._collection(project_id)
        embedder, _backend = get_embedder()
        total = 0

        for start in range(0, len(chunks), batch_size):
            batch = chunks[start:start + batch_size]
            texts = [c.get("text", "") for c in batch]
            metadatas = [
                self._clean_metadata(c.get("metadata", {}), doc_id) for c in batch
            ]
            ids = [f"{doc_id}_chunk_{start + i}" for i in range(len(batch))]
            embeddings = embedder.encode(texts)

            collection.add(
                documents=texts, embeddings=embeddings,
                metadatas=metadatas, ids=ids,
            )
            total += len(batch)

        return total

    # ─── Arama ────────────────────────────────────────────────────────
    def search(
        self,
        query: str,
        top_k: Optional[int] = None,
        project_id: Optional[str] = None,
        where: Optional[Dict] = None,
    ) -> List[Dict]:
        """Sorguya en benzer parçaları getirir."""
        top_k = top_k or settings.TOP_K
        try:
            collection = self._collection(project_id)

            count = collection.count()
            if count == 0:
                return []

            embedder, _backend = get_embedder()
            query_embedding = embedder.encode([query])

            results = collection.query(
                query_embeddings=query_embedding,
                n_results=min(top_k, count),
                include=["documents", "metadatas", "distances"],
                where=where or None,
            )
        except Exception as exc:
            # Eski/uyumsuz bir Chroma şeması makale üretimini düşürmemeli.
            # Kaynaklar diskte kalır; vektörler yeniden indekslenene kadar
            # üretim bağlamsız olarak devam eder.
            print(f"[VectorStore] Arama kullanılamıyor, boş bağlam kullanılıyor: {exc}")
            return []

        chunks: List[Dict] = []
        documents = results.get("documents") or [[]]
        metadatas = results.get("metadatas") or [[]]
        distances = results.get("distances") or [[]]

        for i, doc in enumerate(documents[0]):
            chunks.append({
                "text": doc,
                "metadata": metadatas[0][i] if metadatas and metadatas[0] else {},
                "distance": distances[0][i] if distances and distances[0] else 0.0,
            })
        return chunks

    # ─── Silme ve Temizleme ───────────────────────────────────────────
    def delete_document(self, doc_id: str, project_id: Optional[str] = None) -> int:
        """Bir belgeye ait not ve tam kaynak parçalarını siler."""
        collection = self._collection(project_id)
        removed = 0
        for stored_id in (doc_id, f"{doc_id}__raw"):
            try:
                existing = collection.get(where={"doc_id": stored_id}, include=[])
                ids = existing.get("ids") or []
                if ids:
                    collection.delete(ids=ids)
                    removed += len(ids)
            except Exception as e:
                print(f"[VectorStore] Silme hatası ({stored_id}): {e}")
        return removed

    def clear_project(self, project_id: Optional[str] = None) -> bool:
        """Kasanın vektör koleksiyonunu boşaltır."""
        pid = self.store._safe_id(project_id or settings.DEFAULT_PROJECT_ID)
        try:
            client = self._open.get(pid)
            if client is None:
                client = (chromadb.PersistentClient(
                    path=self.db_path(pid),
                    settings=ChromaSettings(anonymized_telemetry=False),
                ), None)
            client[0].delete_collection(self.collection_name(pid))
            self.close_project(pid)
            self._collection(pid)  # boş koleksiyonu yeniden oluştur
            return True
        except Exception as e:
            print(f"[VectorStore] Temizleme hatası: {e}")
            return False

    def clear_all(self) -> bool:
        """Geriye dönük uyumluluk: varsayılan kasanın koleksiyonunu temizler."""
        return self.clear_project(settings.DEFAULT_PROJECT_ID)

    # ─── İstatistik ───────────────────────────────────────────────────
    def get_stats(self, project_id: Optional[str] = None) -> Dict:
        """Kasanın vektör istatistikleri."""
        pid = self.store._safe_id(project_id or settings.DEFAULT_PROJECT_ID)
        count = 0
        try:
            count = self._collection(pid).count()
        except Exception as e:
            print(f"[VectorStore] İstatistik hatası: {e}")

        _embedder, backend = get_embedder()
        return {
            "project_id": pid,
            "collection": self.collection_name(pid),
            "total_chunks": count,
            "db_path": self.store.sub_path(pid, "vectordb"),
            "embedder": backend,
            "open_projects": self.open_projects(),
            "max_open": self._max_open,
            "index_manifest": self._read_manifest(pid),
        }

    def _read_manifest(self, project_id: str) -> Dict:
        try:
            with open(self.manifest_path(project_id), "r", encoding="utf-8") as file:
                data = json.load(file)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def list_projects_stats(self) -> List[Dict]:
        """Kasa bazlı disk kullanımı (DB açmadan, hızlı)."""
        out: List[Dict] = []
        for meta in self.store.list_projects():
            pid = meta["id"]
            db_dir = self.store.sub_path(pid, "vectordb")
            size = 0
            if os.path.isdir(db_dir):
                for name in os.listdir(db_dir):
                    full = os.path.join(db_dir, name)
                    if os.path.isfile(full):
                        size += os.path.getsize(full)
            out.append({
                "project_id": pid,
                "title": meta.get("title", ""),
                "db_size_bytes": size,
                "is_open": pid in self._open,
            })
        return out

    # ── Eski (Tek Havuzlu) Veritabanından Taşıma ─────────────────────
    @staticmethod
    def _write_marker(marker_path: str, payload: Dict) -> None:
        try:
            os.makedirs(os.path.dirname(marker_path), exist_ok=True)
            with open(marker_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[VectorStore] İşaret dosyası yazılamadı: {e}")

    def migrate_legacy(self, target_project: Optional[str] = None) -> Dict:
        """
        Eski tek havuzlu `academic_papers` koleksiyonunu varsayılan kasaya taşır.

        Parçalar mevcut embedder ile yeniden vektörlenir. İşlem yalnızca bir kez
        çalışır; sonucu `data/projects/.legacy_migrated.json` dosyasına yazılır.
        """
        projects_root = os.path.abspath(settings.PROJECTS_ROOT)
        marker = os.path.join(projects_root, ".legacy_migrated.json")
        if os.path.isfile(marker):
            return {"migrated": 0, "documents": 0, "skipped": True,
                    "reason": "Eski veritabanı daha önce taşındı."}

        legacy_path = os.path.abspath(settings.VECTOR_DB_PATH)
        result = {"migrated": 0, "documents": 0, "skipped": False, "reason": ""}

        if not os.path.isdir(legacy_path):
            result.update(skipped=True, reason="Eski vektör klasörü yok.")
            self._write_marker(marker, result)
            return result

        try:
            client = chromadb.PersistentClient(
                path=legacy_path,
                settings=ChromaSettings(anonymized_telemetry=False),
            )
            legacy = client.get_collection("academic_papers")
        except Exception as e:
            result.update(skipped=True, reason=f"Eski koleksiyon yok: {e}")
            self._write_marker(marker, result)
            return result

        pid = self.store._safe_id(target_project or settings.DEFAULT_PROJECT_ID)
        self.store.ensure_project(pid)

        if self._collection(pid).count() > 0:
            result.update(skipped=True, reason="Hedef kasada zaten vektör verisi var.")
            self._write_marker(marker, result)
            return result

        total = legacy.count()
        grouped: Dict[str, List[Dict]] = {}
        offset = 0

        while offset < total:
            page = legacy.get(limit=200, offset=offset,
                              include=["documents", "metadatas"])
            documents = page.get("documents") or []
            metadatas = page.get("metadatas") or []
            ids = page.get("ids") or []
            if not documents:
                break

            for i, text in enumerate(documents):
                chunk_id = ids[i] if i < len(ids) else ""
                doc_id = chunk_id.rsplit("_chunk_", 1)[0] if "_chunk_" in chunk_id else "legacy"
                meta = dict(metadatas[i] or {}) if i < len(metadatas) else {}
                meta.pop("chunk_index", None)
                grouped.setdefault(doc_id, []).append({"text": text, "metadata": meta})

            offset += len(documents)

        for doc_id, chunks in grouped.items():
            self.add_documents(chunks, doc_id, project_id=pid)
            result["migrated"] += len(chunks)
            result["documents"] += 1

        result["reason"] = f"{result['documents']} belge / {result['migrated']} parça taşındı."
        self._write_marker(marker, result)
        print(f"[VectorStore] Eski veritabanı taşındı -> {pid}: {result['reason']}")
        return result


# Singleton
vector_store = VectorStore()
