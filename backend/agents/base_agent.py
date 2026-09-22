"""
Temel Ajan Sınıfı - Tüm bölüm ajanlarının atası.
"""
from abc import ABC, abstractmethod
from typing import Dict, Optional, List
from backend.models.model_manager import model_manager
from backend.rag.retriever import retriever
from backend.prompt.templates import RAG_SYSTEM_PROMPT


SECTION_OUTPUT_TARGETS = {
    "title": {"min_words": 5, "paragraphs": 1},
    "abstract": {"min_words": 180, "paragraphs": 2},
    "introduction": {"min_words": 450, "paragraphs": 4},
    "materials_methods": {"min_words": 450, "paragraphs": 4},
    "results_discussion": {"min_words": 550, "paragraphs": 5},
    "conclusion": {"min_words": 250, "paragraphs": 3},
}


class BaseAgent(ABC):
    """
    Her akademik bölüm için bağımsız çalışan ajan.
    Kendi modelini, istemini ve RAG bağlamını yönetir.
    """

    def __init__(
        self,
        agent_id: str,
        section_name: str,
        model: str,
        provider: str = "ollama"
    ):
        self.agent_id = agent_id
        self.section_name = section_name
        self.model = model
        self.provider = provider
        self.status = "idle"  # idle, running, completed, error
        self.result: Optional[str] = None
        self.error: Optional[str] = None

    @abstractmethod
    def build_prompt(self, context: Dict) -> List[Dict[str, str]]:
        """Bölüme özel mesaj listesini oluşturur."""
        pass

    def retrieve_context(self, query: str, project_id: Optional[str] = None) -> List[Dict]:
        """
        Kasadan ilgili bağlamı toplar.
        Önce hafif indeksten kaynak seçer, sonra o kaynakların parçalarını çeker.
        """
        return retriever.retrieve_index_first(query, project_id=project_id)

    async def execute(self, context: Dict) -> str:
        """Ajanı çalıştırır."""
        self.status = "running"
        try:
            messages = self.build_prompt(context)
            result = await model_manager.generate(
                provider=self.provider,
                model=self.model,
                messages=messages,
                temperature=context.get("temperature", 0.55),
                max_tokens=context.get("max_tokens", 4096),
                stream=False
            )

            # Small models sometimes answer the request with a summary. Retry
            # using one coherent user turn instead of appending a second user
            # message, which several chat backends handle poorly.
            expansion_attempts = 0
            while self._needs_expansion(result) and expansion_attempts < 1:
                target = SECTION_OUTPUT_TARGETS.get(self.section_name, {})
                expansion_prompt = (
                    f"{messages[1]['content']}\n\n"
                    f"MANDATORY REVISION {expansion_attempts + 1}: The draft below is not a complete "
                    f"{self.section_name} section. Rewrite it from scratch with at least "
                    f"{target.get('min_words', 250)} words in "
                    f"{target.get('paragraphs', 3)} substantive paragraphs. "
                    "Develop the supported mechanisms, comparisons, limitations, and transitions. "
                    "Do not summarize, apologize, explain the task, or invent evidence. "
                    "Return only the complete section in the requested manuscript language.\n\n"
                    f"DRAFT TO REPLACE:\n{result}"
                )
                result = await model_manager.generate(
                    provider=self.provider,
                    model=self.model,
                    messages=[messages[0], {"role": "user", "content": expansion_prompt}],
                    temperature=max(0.6, context.get("temperature", 0.55)),
                    max_tokens=max(8192, context.get("max_tokens", 8192)),
                    stream=False
                )
                expansion_attempts += 1

            self.result = result
            self.status = "completed"
            return result
        except Exception as e:
            self.status = "error"
            self.error = str(e)
            raise

    def _needs_expansion(self, result: str) -> bool:
        """Kısa veya tek paragraflı bölüm çıktısını tespit eder."""
        target = SECTION_OUTPUT_TARGETS.get(self.section_name)
        if not target:
            return False
        text = (result or "").strip()
        words = len(text.split())
        paragraphs = len([part for part in text.split("\n\n") if part.strip()])
        return words < target["min_words"] or paragraphs < target["paragraphs"]

    def get_status(self) -> Dict:
        """Ajan durumunu döndürür."""
        return {
            "agent_id": self.agent_id,
            "section": self.section_name,
            "model": self.model,
            "provider": self.provider,
            "status": self.status,
            "has_result": self.result is not None,
            "error": self.error
        }