"""
Orkestratör - Tüm bölüm ajanlarını paralel yönetir.
"""
import asyncio
from typing import Dict, List, Optional, Callable
from backend.agents.section_agents import SectionAgent
from backend.rag.retriever import retriever
from config import settings


class Orchestrator:
    """
    Akademik makale üretim orkestratörü.
    Bölüm ajanlarını paralel çalıştırır, sonuçları toplar.
    """

    def __init__(self):
        self.agents: Dict[str, SectionAgent] = {}
        self.results: Dict[str, str] = {}
        self.max_parallel = settings.MAX_PARALLEL_AGENTS

    def configure_agents(
        self,
        agent_configs: Dict[str, Dict],
        research_context: Dict
    ):
        """
        Ajanları yapılandırır.

        agent_configs formatı:
        {
            "title": {"model": "llama3:8b", "provider": "ollama"},
            "abstract": {"model": "gpt-4o", "provider": "openai"},
            "introduction": {"model": "llama3:8b", "provider": "ollama"},
            ...
        }
        """
        self.agents = {}
        self.results = {}
        self.research_context = research_context

        for section_type, config in agent_configs.items():
            agent = SectionAgent(
                section_type=section_type,
                model=config["model"],
                provider=config.get("provider", "ollama"),
                agent_id=f"agent_{section_type}"
            )
            self.agents[section_type] = agent

    async def run_all_parallel(
        self,
        progress_callback: Optional[Callable] = None
    ) -> Dict[str, str]:
        """
        Tüm ajanları paralel çalıştırır.
        Her ajan kendi RAG bağlamını toplar.
        """
        if not self.agents:
            raise RuntimeError("Ajanlar yapılandırılmamış. configure_agents() çağırın.")

        # Her ajan için bağlam topla
        tasks = []
        for section_type, agent in self.agents.items():
            # Bölüme özel sorgu
            query = self._build_section_query(section_type)
            context_chunks = retriever.retrieve(query, top_k=6)

            context = {
                **self.research_context,
                "context_chunks": context_chunks
            }

            task = asyncio.create_task(
                self._run_agent(agent, context, progress_callback)
            )
            tasks.append((section_type, task))

        # Paralel çalıştır (max_parallel sınırlı)
        semaphore = asyncio.Semaphore(self.max_parallel)

        async def limited_run(section_type, task):
            async with semaphore:
                return section_type, await task

        results = await asyncio.gather(
            *[limited_run(st, t) for st, t in tasks],
            return_exceptions=True
        )

        # Sonuçları topla
        for item in results:
            if isinstance(item, Exception):
                print(f"[Orchestrator] Hata: {item}")
                continue
            section_type, result = item
            self.results[section_type] = result

        return self.results

    async def run_single(
        self,
        section_type: str,
        additional_context: Optional[Dict] = None
    ) -> str:
        """Tek bir bölüm ajanını çalıştırır."""
        if section_type not in self.agents:
            raise ValueError(f"Ajan bulunamadı: {section_type}")

        agent = self.agents[section_type]
        query = self._build_section_query(section_type)
        context_chunks = retriever.retrieve(query, top_k=6)

        context = {
            **self.research_context,
            "context_chunks": context_chunks,
            **(additional_context or {})
        }

        result = await agent.execute(context)
        self.results[section_type] = result
        return result

    async def _run_agent(
        self,
        agent: SectionAgent,
        context: Dict,
        callback: Optional[Callable]
    ) -> str:
        """Tek ajan çalıştırma (callback ile)."""
        if callback:
            await callback(agent.agent_id, "running")

        result = await agent.execute(context)

        if callback:
            await callback(agent.agent_id, "completed")

        return result

    def _build_section_query(self, section_type: str) -> str:
        """Bölüm tipine göre RAG sorgusu oluşturur."""
        topic = self.research_context.get("research_topic", "")
        objective = self.research_context.get("research_objective", "")

        queries = {
            "title": f"{topic} {objective}",
            "abstract": f"{topic} methodology results conclusion {objective}",
            "introduction": f"{topic} background literature gap {objective}",
            "materials_methods": f"{topic} methodology methods data collection analysis",
            "results_discussion": f"{topic} results findings discussion comparison",
            "conclusion": f"{topic} conclusion implications future research {objective}"
        }
        return queries.get(section_type, f"{topic} {objective}")

    def get_all_status(self) -> List[Dict]:
        """Tüm ajanların durumunu döndürür."""
        return [agent.get_status() for agent in self.agents.values()]

    def get_results(self) -> Dict[str, str]:
        """Üretilen tüm bölüm sonuçlarını döndürür."""
        return self.results

    def assemble_paper(self) -> str:
        """Tüm bölümleri birleştirerek tam makale oluşturur."""
        order = [
            "title", "abstract", "introduction",
            "materials_methods", "results_discussion", "conclusion"
        ]
        parts = []
        for section in order:
            if section in self.results:
                header = self._section_header(section)
                parts.append(f"{header}\n\n{self.results[section]}")
        return "\n\n---\n\n".join(parts)

    def _section_header(self, section_type: str) -> str:
        headers = {
            "title": "",
            "abstract": "## Özet (Abstract)",
            "introduction": "## 1. Giriş (Introduction)",
            "materials_methods": "## 2. Materyal ve Metot (Materials & Methods)",
            "results_discussion": "## 3. Bulgular ve Tartışma (Results & Discussion)",
            "conclusion": "## 4. Sonuç (Conclusion)"
        }
        return headers.get(section_type, f"## {section_type}")


# Singleton
orchestrator = Orchestrator()