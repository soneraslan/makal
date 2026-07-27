"""
RAG Motoru - Kanıta dayalı akademik metin üretimi.
Yalnızca sağlanan bağlam parçalarına dayanır.
"""
from typing import List, Dict, Optional, AsyncGenerator
from backend.models.model_manager import model_manager
from backend.prompt.templates import RAG_SYSTEM_PROMPT
from config import settings


class RAGEngine:
    """
    Retrieval-Augmented Generation motoru.
    Vektör veritabanından çekilen chunks ile grounded metin üretir.
    """

    def __init__(self):
        self.default_model = settings.OLLAMA_RAG_MODEL

    async def generate_grounded_text(
        self,
        query: str,
        context_chunks: List[Dict],
        model: Optional[str] = None,
        provider: str = "ollama",
        section_type: str = "general",
        additional_instructions: str = ""
    ) -> str:
        """
        Sağlanan bağlam parçalarına dayalı akademik metin üretir.

        Args:
            query: Kullanıcının talebi / bölüm açıklaması
            context_chunks: Vektör DB'den çekilen kaynak parçaları
            model: Kullanılacak model
            provider: "ollama" veya "openai"
            section_type: Üretilecek bölüm tipi
            additional_instructions: Ek talimatlar
        """
        model = model or self.default_model

        # Bağlam parçalarını formatla
        formatted_context = self._format_chunks(context_chunks)

        # Sistem istemi
        system = RAG_SYSTEM_PROMPT

        # Kullanıcı mesajı
        user_msg = f"""CONTEXT CHUNKS:
{formatted_context}

TASK INSTRUCTIONS:
{query}

{f'ADDITIONAL INSTRUCTIONS: {additional_instructions}' if additional_instructions else ''}

Draft the requested section by seamlessly integrating the provided evidence and inline citations. Ensure smooth logical transitions between synthesized source points."""

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg}
        ]

        result = await model_manager.generate(
            provider=provider,
            model=model,
            messages=messages,
            temperature=0.4,
            max_tokens=4096,
            stream=False
        )
        return result

    async def generate_grounded_text_stream(
        self,
        query: str,
        context_chunks: List[Dict],
        model: Optional[str] = None,
        provider: str = "ollama",
        additional_instructions: str = ""
    ) -> AsyncGenerator[str, None]:
        """Streaming RAG üretimi."""
        model = model or self.default_model
        formatted_context = self._format_chunks(context_chunks)

        messages = [
            {"role": "system", "content": RAG_SYSTEM_PROMPT},
            {"role": "user", "content": f"""CONTEXT CHUNKS:
{formatted_context}

TASK: {query}
{f'ADDITIONAL: {additional_instructions}' if additional_instructions else ''}"""}
        ]

        stream = await model_manager.generate(
            provider=provider,
            model=model,
            messages=messages,
            temperature=0.4,
            max_tokens=4096,
            stream=True
        )
        async for token in stream:
            yield token

    def _format_chunks(self, chunks: List[Dict]) -> str:
        """Kaynak parçalarını alıntı formatında düzenler."""
        formatted = []
        for i, chunk in enumerate(chunks, 1):
            meta = chunk.get("metadata", {})
            author = meta.get("author", "Bilinmeyen")
            title = meta.get("title", "Başlıksız")
            year = meta.get("year", "t.y.")
            page = meta.get("page", "?")
            text = chunk.get("text", "")

            formatted.append(
                f"[Chunk {i}] [Author/Title: {author}/{title}, Year: {year}, p. {page}]\n"
                f"{text}\n"
            )
        return "\n---\n".join(formatted)


# Singleton
rag_engine = RAGEngine()