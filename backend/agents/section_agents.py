"""
Bölüm Ajanları - Her IMRaD bölümü için özelleştirilmiş ajanlar.
"""
from typing import Dict, List
from backend.agents.base_agent import BaseAgent
from backend.prompt.templates import SECTION_PROMPTS, RAG_SYSTEM_PROMPT


class SectionAgent(BaseAgent):
    """
    Akademik makale bölümleri için genel ajan.
    section_type'a göre uygun istemi seçer.
    """

    SECTION_TYPES = [
        "title", "abstract", "introduction",
        "materials_methods", "results_discussion", "conclusion"
    ]

    def __init__(
        self,
        section_type: str,
        model: str,
        provider: str = "ollama",
        agent_id: str = None
    ):
        if section_type not in self.SECTION_TYPES:
            raise ValueError(
                f"Geçersiz bölüm tipi: {section_type}. "
                f"Geçerli: {self.SECTION_TYPES}"
            )

        super().__init__(
            agent_id=agent_id or f"agent_{section_type}",
            section_name=section_type,
            model=model,
            provider=provider
        )
        self.section_type = section_type

    def build_prompt(self, context: Dict) -> List[Dict[str, str]]:
        """
        Bölüm tipine göre sistem + kullanıcı mesajı oluşturur.

        context keys:
            - research_topic: str
            - research_objective: str
            - context_chunks: List[Dict] (RAG'dan)
            - additional_notes: str (opsiyonel)
            - previous_sections: Dict (opsiyonel, önceki bölümler)
        """
        section_instruction = SECTION_PROMPTS.get(self.section_type, "")

        # RAG bağlamını formatla
        chunks = context.get("context_chunks", [])
        formatted_context = self._format_chunks(chunks)

        # Kullanıcı mesajı
        user_content = f"""RESEARCH TOPIC: {context.get('research_topic', '')}
RESEARCH OBJECTIVE: {context.get('research_objective', '')}

CONTEXT CHUNKS (from user's research library):
{formatted_context}

SECTION TO WRITE: {self.section_type.upper()}

SECTION INSTRUCTIONS:
{section_instruction}

{f"ADDITIONAL NOTES: {context['additional_notes']}" if context.get('additional_notes') else ''}

{self._format_previous_sections(context.get('previous_sections', {}))}

Generate the {self.section_type} section now. Use ONLY the provided context chunks for factual claims. Include inline citations in [Author/Title, Year, p. X] format."""

        messages = [
            {"role": "system", "content": RAG_SYSTEM_PROMPT},
            {"role": "user", "content": user_content}
        ]
        return messages

    def _format_chunks(self, chunks: List[Dict]) -> str:
        if not chunks:
            return "[No context chunks available - state evidence gaps explicitly]"

        formatted = []
        for i, chunk in enumerate(chunks, 1):
            meta = chunk.get("metadata", {})
            author = meta.get("author", "Bilinmeyen")
            title = meta.get("title", "Başlıksız")
            year = meta.get("year", "t.y.")
            page = meta.get("page", "?")
            text = chunk.get("text", "")
            formatted.append(
                f"[Chunk {i}] [{author}/{title}, {year}, p. {page}]\n{text}"
            )
        return "\n---\n".join(formatted)

    def _format_previous_sections(self, prev: Dict) -> str:
        if not prev:
            return ""
        parts = ["PREVIOUSLY COMPLETED SECTIONS (for continuity):"]
        for section, text in prev.items():
            # İlk 500 karakter yeterli
            parts.append(f"\n[{section.upper()}]:\n{text[:500]}...")
        return "\n".join(parts)