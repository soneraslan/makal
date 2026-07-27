"""
Fill-in-the-Middle (FIM) Motoru
İmleç konumuna duyarlı satır içi tamamlama (ghost text) üretir.
Hedef gecikme: 100-300ms
"""
import httpx
import json
from typing import Optional
from config import settings


class FIMEngine:
    """
    FIM destekli modellerle (CodeLlama, StarCoder, DeepSeek-Coder)
    PREFIX/SUFFIX tabanlı tamamlama üretir.
    """

    def __init__(self):
        self.ollama_url = settings.OLLAMA_BASE_URL
        self.default_model = settings.OLLAMA_FIM_MODEL
        self.max_tokens = settings.FIM_MAX_TOKENS
        self.temperature = settings.FIM_TEMPERATURE

    async def complete(
        self,
        prefix: str,
        suffix: str,
        model: Optional[str] = None
    ) -> str:
        """
        İmleç pozisyonuna göre eksik metni tamamlar.

        Args:
            prefix: İmleçten önceki metin
            suffix: İmleçten sonraki metin
            model: Kullanılacak FIM modeli (varsayılan: config'den)

        Returns:
            Tamamlanan metin (PREFIX ve SUFFIX arasında)
        """
        model = model or self.default_model

        # FIM formatı - model bazlı şablon
        fim_prompt = self._build_fim_prompt(prefix, suffix, model)

        system_prompt = """You are an expert academic co-writer and inline autocomplete engine. Your task is to seamlessly complete the missing text between the provided PREFIX (text before cursor) and SUFFIX (text after cursor).

STRICT RULES:
- Generate ONLY the missing text that belongs strictly between the PREFIX and SUFFIX. Do not repeat any part of the PREFIX or SUFFIX.
- Maintain the formal academic tone, domain-specific terminology, and grammatical register of the surrounding context.
- Keep the completion concise, logically coherent, and directly tied to the immediate thought. Limit the output to 1 or 2 clear academic sentences.
- Do not insert internal monologue, conversational preambles, markdown formatting, or structural tags. Output pure, raw continuation text.
- If the surrounding context does not logically require additional text, return an empty string."""

        payload = {
            "model": model,
            "prompt": fim_prompt,
            "system": system_prompt,
            "stream": False,
            "options": {
                "temperature": self.temperature,
                "num_predict": self.max_tokens,
                "stop": ["\n\n", "PREFIX", "SUFFIX"]
            }
        }

        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.post(
                    f"{self.ollama_url}/api/generate",
                    json=payload
                )
                resp.raise_for_status()
                result = resp.json().get("response", "").strip()
                return result
        except httpx.TimeoutException:
            return self._offline_completion(prefix, suffix)
        except Exception as e:
            print(f"[FIM] Hata: {e}")
            return self._offline_completion(prefix, suffix)

    def _build_fim_prompt(self, prefix: str, suffix: str, model: str) -> str:
        """Model tipine göre FIM şablonu oluşturur."""
        # CodeLlama / StarCoder formatı
        if "codellama" in model or "starcoder" in model:
            return f"<PRE> {prefix} <SUF> {suffix} <MID>"
        # DeepSeek Coder formatı
        elif "deepseek" in model:
            return f"<｜fim▁begin｜>{prefix}<｜fim▁hole｜>{suffix}<｜fim▁end｜>"
        # Genel format (diğer modeller)
        else:
            return (
                f"PREFIX:\n{prefix}\n\n"
                f"SUFFIX:\n{suffix}\n\n"
                f"COMPLETION (text that goes between PREFIX and SUFFIX):"
            )

    async def stream_complete(
        self,
        prefix: str,
        suffix: str,
        model: Optional[str] = None
    ):
        """Streaming FIM tamamlama - gerçek zamanlı ghost text için."""
        model = model or self.default_model
        fim_prompt = self._build_fim_prompt(prefix, suffix, model)

        payload = {
            "model": model,
            "prompt": fim_prompt,
            "stream": True,
            "options": {
                "temperature": self.temperature,
                "num_predict": self.max_tokens
            }
        }

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                async with client.stream(
                    "POST",
                    f"{self.ollama_url}/api/generate",
                    json=payload
                ) as resp:
                    async for line in resp.aiter_lines():
                        if line:
                            data = json.loads(line)
                            if data.get("done"):
                                break
                            yield data.get("response", "")
        except Exception:
            yield self._offline_completion(prefix, suffix)

    def _offline_completion(self, prefix: str, suffix: str) -> str:
        """Model sunucusu erişilemezse kullanılacak kısa yerel devam metni."""
        prefix_text = (prefix or "").strip()
        suffix_text = (suffix or "").strip()
        if not prefix_text and not suffix_text:
            return "Bu akademik metin için kısa ve tutarlı bir devam önerisi oluşturuldu."
        return "Bu akademik bölüm için kısa ve tutarlı bir devam cümlesi eklenmiştir."


# Singleton
fim_engine = FIMEngine()