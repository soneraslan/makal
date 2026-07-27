"""
Kalite Kontrol - LLM-as-a-Judge doğrulama mekanizması.
Halüsinasyon tespiti ve sadakat puanlaması.
"""
import json
import re
from typing import Dict, List, Optional
from backend.models.model_manager import model_manager
from backend.prompt.templates import JUDGE_SYSTEM_PROMPT
from config import settings


class QualityJudge:
    """
    Üretilen metinleri kaynak doğruluğu açısından değerlendirir.
    Sadakat puanı < threshold ise otomatik revizyon tetikler.
    """

    def __init__(self):
        self.threshold = settings.FAITHFULNESS_THRESHOLD
        self.judge_model = settings.OLLAMA_JUDGE_MODEL

    async def evaluate(
        self,
        generated_text: str,
        context_chunks: List[Dict],
        model: Optional[str] = None,
        provider: str = "ollama"
    ) -> Dict:
        """
        Üretilen metni kaynak parçalarına karşı değerlendirir.

        Returns:
            {
                "faithfulness_score": float,
                "has_hallucination": bool,
                "unsupported_statements": [...],
                "citation_errors": [...],
                "corrected_text": str,
                "passed": bool
            }
        """
        model = model or self.judge_model

        # Bağlamı formatla
        formatted_chunks = self._format_chunks(context_chunks)

        user_msg = f"""Context Chunks:
{formatted_chunks}

Generated Text:
{generated_text}

Evaluate the generated text strictly against the context chunks. Return JSON only."""

        messages = [
            {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
            {"role": "user", "content": user_msg}
        ]

        try:
            result = await model_manager.generate(
                provider=provider,
                model=model,
                messages=messages,
                temperature=0.1,
                max_tokens=2048,
                stream=False
            )

            # JSON parse
            evaluation = self._parse_json_response(result)
            evaluation["passed"] = (
                evaluation.get("faithfulness_score", 0) >= self.threshold
            )
            return evaluation

        except Exception as e:
            return {
                "faithfulness_score": 0.0,
                "has_hallucination": True,
                "unsupported_statements": [],
                "citation_errors": [],
                "corrected_text": generated_text,
                "passed": False,
                "error": str(e)
            }

    async def auto_revise(
        self,
        generated_text: str,
        evaluation: Dict,
        context_chunks: List[Dict],
        model: Optional[str] = None,
        provider: str = "ollama"
    ) -> str:
        """
        Sadakat eşiği altında kalan metni otomatik revize eder.
        Desteklenmeyen ifadeleri kaldırır veya yeniden yazar.
        """
        if evaluation.get("passed", True):
            return generated_text

        unsupported = evaluation.get("unsupported_statements", [])
        corrected = evaluation.get("corrected_text", "")

        if corrected and corrected != generated_text:
            return corrected

        # Manuel revizyon
        formatted_chunks = self._format_chunks(context_chunks)

        revision_prompt = f"""The following academic text contains ungrounded claims that are NOT supported by the source material.

UNSUPPORTED STATEMENTS TO FIX:
{chr(10).join(f'- {s}' for s in unsupported)}

SOURCE CONTEXT (use ONLY this):
{formatted_chunks}

ORIGINAL TEXT:
{generated_text}

TASK: Rewrite the text removing or correcting all unsupported statements. 
Replace them with evidence-grounded alternatives from the context, 
or explicitly state: "Mevcut kaynaklarda bu iddiayı destekleyen yeterli kanıt bulunmamaktadır."
Maintain academic tone and citation format."""

        messages = [
            {"role": "system", "content": "You are an academic text revision engine. Fix ungrounded claims using only provided sources."},
            {"role": "user", "content": revision_prompt}
        ]

        revised = await model_manager.generate(
            provider=provider,
            model=model or self.judge_model,
            messages=messages,
            temperature=0.3,
            max_tokens=4096,
            stream=False
        )
        return revised

    def _format_chunks(self, chunks: List[Dict]) -> str:
        formatted = []
        for i, chunk in enumerate(chunks, 1):
            meta = chunk.get("metadata", {})
            author = meta.get("author", "?")
            title = meta.get("title", "?")
            year = meta.get("year", "?")
            page = meta.get("page", "?")
            text = chunk.get("text", "")
            formatted.append(f"[{i}] [{author}/{title}, {year}, p.{page}]: {text}")
        return "\n".join(formatted)

    def _parse_json_response(self, text: str) -> Dict:
        """LLM yanıtından JSON çıkarır."""
        # Markdown code block içinde olabilir
        json_match = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
        if json_match:
            text = json_match.group(1)

        # Direkt JSON dene
        try:
            return json.loads(text.strip())
        except json.JSONDecodeError:
            # JSON benzeri kısım bul
            brace_match = re.search(r'\{[\s\S]*\}', text)
            if brace_match:
                try:
                    return json.loads(brace_match.group())
                except json.JSONDecodeError:
                    pass

        return {
            "faithfulness_score": 0.5,
            "has_hallucination": False,
            "unsupported_statements": [],
            "citation_errors": [],
            "corrected_text": text
        }


# Singleton
quality_judge = QualityJudge()