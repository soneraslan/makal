"""
Bölüm Ajanları - Her IMRaD bölümü için özelleştirilmiş ajanlar.
"""
from typing import Dict, List
from backend.agents.base_agent import BaseAgent
from backend.prompt.templates import (
    SECTION_PROMPTS, RAG_SYSTEM_PROMPT, CITEKEY_RULES, HUMAN_STYLE_RULES,
)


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
            - research_topic, research_objective: str
            - context_chunks: List[Dict] (kasadan gelen parçalar; citekey taşır)
            - language: "tr" | "en"
            - citation_style: seçilen dergi formatı (bilgi amaçlı)
            - style_profile: insansı yazım profili anahtarı
            - voice_sample: yazarın kendi metin örneği (opsiyonel)
            - additional_notes: str (opsiyonel)
            - previous_sections: Dict (opsiyonel)
        """
        from backend.style.profiles import get_profile

        section_instruction = SECTION_PROMPTS.get(self.section_type, "")
        chunks = context.get("context_chunks", [])
        formatted_context = self._format_chunks(chunks)

        profile = get_profile(context.get("style_profile") or "")
        language = context.get("language") or "tr"
        language_line = (
            "Write the manuscript in Turkish." if str(language).lower().startswith("tr")
            else "Write the manuscript in English."
        )

        voice_block = ""
        voice_sample = (context.get("voice_sample") or "").strip()
        if voice_sample:
            voice_block = (
                "\nAUTHOR'S OWN WRITING SAMPLE (match this voice and rhythm; "
                f"never copy its sentences):\n\"\"\"\n{voice_sample[:1200]}\n\"\"\"\n"
            )

        system_content = "\n\n".join([
            RAG_SYSTEM_PROMPT,
            CITEKEY_RULES,
            HUMAN_STYLE_RULES,
            f"OUTPUT LANGUAGE: {language_line}",
            "OUTPUT CONTRACT: Return a complete manuscript section, not an outline, summary, refusal, or introductory sentence. Follow the requested word and paragraph targets unless the evidence is genuinely insufficient.",
            f"STYLE PROFILE ({profile['label']}): {profile['prompt']}",
        ])

        user_content = f"""RESEARCH TOPIC: {context.get('research_topic', '')}
RESEARCH OBJECTIVE: {context.get('research_objective', '')}
MANUSCRIPT LANGUAGE: {language_line}

CONTEXT CHUNKS (retrieved from the author's own vault - use these citekeys):
{formatted_context}

SECTION TO WRITE: {self.section_type.upper()}

SECTION INSTRUCTIONS:
{section_instruction}
{voice_block}
{f"ADDITIONAL NOTES: {context['additional_notes']}" if context.get('additional_notes') else ''}

{self._format_previous_sections(context.get('previous_sections', {}))}

Write the {self.section_type} section now. Keep the requested language, cite ONLY via
[[@CiteKey]] tokens taken from the context chunks above, and make the prose read like an
experienced human researcher wrote it. Meet the target word count and paragraph count
specified in SECTION INSTRUCTIONS. Do not produce a short abstract-like paragraph.
Before finishing, check every factual sentence: either support it with a matching context
chunk and its exact citekey token, or remove it. Never add a reference token without using
evidence from that source chunk."""

        return [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ]

    def _format_chunks(self, chunks: List[Dict]) -> str:
        if not chunks:
            return ("[No context chunks available. State explicitly in the requested "
                    "language that the current vault does not contain supporting evidence.]")

        formatted = []
        for i, chunk in enumerate(chunks, 1):
            meta = chunk.get("metadata", {})
            citekey = meta.get("citekey") or "KAYNAK_YOK"
            authors = meta.get("authors", "Bilinmeyen")
            title = meta.get("title", "Başlıksız")
            year = meta.get("year", "t.y.")
            page = meta.get("page", "")
            section = meta.get("section", "")
            text = chunk.get("text", "")

            header = (f"[Chunk {i}] citekey: {citekey} | authors: {authors} | "
                      f"year: {year} | title: {title}")
            if section:
                header += f" | section: {section}"
            if page:
                header += f" | page: {page}"
            formatted.append(f"{header}\n{text}")
        return "\n---\n".join(formatted)

    def _format_previous_sections(self, prev: Dict) -> str:
        if not prev:
            return ""
        parts = ["PREVIOUSLY COMPLETED SECTIONS (for continuity):"]
        for section, text in prev.items():
            # İlk 500 karakter yeterli
            parts.append(f"\n[{section.upper()}]:\n{text[:500]}...")
        return "\n".join(parts)