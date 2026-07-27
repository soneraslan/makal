"""
Temel Ajan Sınıfı - Tüm bölüm ajanlarının atası.
"""
from abc import ABC, abstractmethod
from typing import Dict, Optional, List
from backend.models.model_manager import model_manager
from backend.rag.retriever import retriever
from backend.prompt.templates import RAG_SYSTEM_PROMPT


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

    def retrieve_context(self, query: str) -> List[Dict]:
        """RAG bağlamını toplar."""
        return retriever.retrieve(query, top_k=6)

    async def execute(self, context: Dict) -> str:
        """Ajanı çalıştırır."""
        self.status = "running"
        try:
            messages = self.build_prompt(context)
            result = await model_manager.generate(
                provider=self.provider,
                model=self.model,
                messages=messages,
                temperature=0.5,
                max_tokens=4096,
                stream=False
            )
            self.result = result
            self.status = "completed"
            return result
        except Exception as e:
            self.status = "error"
            self.error = str(e)
            raise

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