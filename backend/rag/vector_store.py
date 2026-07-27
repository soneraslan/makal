"""
Vektör Veritabanı - ChromaDB tabanlı yerel depolama.
"""
import chromadb
from chromadb.config import Settings as ChromaSettings
from sentence_transformers import SentenceTransformer
from typing import List, Dict, Optional
import os
from config import settings


class VectorStore:
    """ChromaDB + Sentence Transformers ile yerel vektör deposu."""

    def __init__(self):
        self.db_path = settings.VECTOR_DB_PATH
        os.makedirs(self.db_path, exist_ok=True)

        self.client = chromadb.PersistentClient(
            path=self.db_path,
            settings=ChromaSettings(anonymized_telemetry=False)
        )
        self.collection = self.client.get_or_create_collection(
            name="academic_papers",
            metadata={"hnsw:space": "cosine"}
        )
        self.embedder = SentenceTransformer(settings.EMBEDDING_MODEL)

    def add_documents(self, chunks: List[Dict], doc_id: str) -> int:
        """Chunk'ları vektör veritabanına ekler."""
        if not chunks:
            return 0

        texts = [c["text"] for c in chunks]
        metadatas = [c["metadata"] for c in chunks]
        ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]

        # Embedding üret
        embeddings = self.embedder.encode(texts).tolist()

        self.collection.add(
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
            ids=ids
        )
        return len(chunks)

    def search(self, query: str, top_k: int = None) -> List[Dict]:
        """Sorguya en benzer chunk'ları döndürür."""
        top_k = top_k or settings.TOP_K

        query_embedding = self.embedder.encode([query]).tolist()

        results = self.collection.query(
            query_embeddings=query_embedding,
            n_results=top_k,
            include=["documents", "metadatas", "distances"]
        )

        chunks = []
        if results["documents"] and results["documents"][0]:
            for i, doc in enumerate(results["documents"][0]):
                chunks.append({
                    "text": doc,
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else 0.0
                })
        return chunks

    def delete_document(self, doc_id: str):
        """Bir belgeye ait tüm chunk'ları siler."""
        try:
            # doc_id ile başlayan tüm ID'leri bul ve sil
            all_data = self.collection.get()
            ids_to_delete = [
                id for id in all_data["ids"]
                if id.startswith(doc_id)
            ]
            if ids_to_delete:
                self.collection.delete(ids=ids_to_delete)
        except Exception as e:
            print(f"[VectorStore] Silme hatası: {e}")

    def get_stats(self) -> Dict:
        """Veritabanı istatistikleri."""
        count = self.collection.count()
        return {
            "total_chunks": count,
            "db_path": self.db_path
        }

    def clear_all(self):
        """Tüm veritabanını temizler."""
        self.client.delete_collection("academic_papers")
        self.collection = self.client.get_or_create_collection(
            name="academic_papers",
            metadata={"hnsw:space": "cosine"}
        )


# Singleton
vector_store = VectorStore()