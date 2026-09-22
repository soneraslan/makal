"""
Orkestratör - Tüm bölüm ajanlarını paralel yönetir.
"""
import asyncio
from typing import Dict, List, Optional, Callable
from backend.agents.section_agents import SectionAgent
from backend.agents.contracts import writer_contract
from backend.citations.styles import resolve_citations
from backend.models.model_manager import ModelUnavailableError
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
        self.errors: Dict[str, Dict] = {}
        self.max_parallel = settings.MAX_PARALLEL_AGENTS
        self.research_context: Dict = {}
        self.project_id: Optional[str] = None
        self.contracts: Dict[str, Dict] = {}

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
        self.errors = {}
        self.research_context = research_context
        self.project_id = research_context.get("project_id")
        self.contracts = {}

        for section_type, config in agent_configs.items():
            agent = SectionAgent(
                section_type=section_type,
                model=(config.get("model") or
                       research_context.get("fim_model") or
                       settings.OLLAMA_FIM_MODEL),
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

        semaphore = asyncio.Semaphore(max(1, self.max_parallel))

        async def limited_run(section_type, agent):
            try:
                async with semaphore:
                    return section_type, await run_section(section_type, agent), None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return section_type, None, exc

        async def run_section(section_type, agent):
            # Bölüme özel sorgu; kasa bazlı iki aşamalı getirim
            query = self._build_section_query(section_type)
            context_chunks = retriever.retrieve_index_first(
                query, project_id=self.project_id
            )

            context = {
                **self.research_context,
                "context_chunks": context_chunks,
                "max_tokens": 8192,
            }
            result = await self._run_agent(agent, context, progress_callback)
            self.contracts[section_type] = writer_contract(section_type, context, result)
            return result

        outcomes = await asyncio.gather(
            *[limited_run(st, agent) for st, agent in self.agents.items()],
        )

        # Sonuçları topla
        for section_type, result, error in outcomes:
            if error:
                retryable = isinstance(error, ModelUnavailableError) and error.retryable
                self.errors[section_type] = {
                    "message": str(error),
                    "type": type(error).__name__,
                    "retryable": retryable,
                }
                print(f"[Orchestrator] {section_type} hatası: {error}")
                continue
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
        context_chunks = retriever.retrieve_index_first(query, project_id=self.project_id)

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

        try:
            result = await agent.execute(context)
        except Exception:
            if callback:
                await callback(agent.agent_id, "error")
            raise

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

    def get_errors(self) -> Dict[str, Dict]:
        """Başarısız bölümlerin kullanıcıya gösterilebilir hata özeti."""
        return dict(self.errors)

    def get_contracts(self) -> Dict[str, Dict]:
        """Her bölümün girdi/kanıt/çıktı sözleşmesi denetimini döndürür."""
        return dict(self.contracts)

    def assemble_paper(self, resolve: bool = True, include_bibliography: bool = True) -> str:
        """
        Tüm bölümleri birleştirerek tam makale oluşturur.

        resolve=True ise `[[@CiteKey]]` jetonları kasanın seçili dergi
        formatına çevrilir ve kaynakça eklenir. resolve=False ise jetonlar
        korunur (kullanıcı editörde düzenlemeye devam edebilir).
        """
        order = [
            "title", "abstract", "introduction",
            "materials_methods", "results_discussion", "conclusion"
        ]
        parts = []
        for section in order:
            if section in self.results:
                header = self._section_header(section)
                parts.append(f"{header}\n\n{self.results[section]}")

        paper = "\n\n---\n\n".join(parts)

        if not (resolve and self.project_id):
            return paper

        from backend.citations.reference_store import reference_store

        refs = reference_store.load(self.project_id)
        if not refs:
            return paper

        try:
            meta = reference_store.store.get_project(self.project_id)
            style_key = meta.get("citation_style") or settings.DEFAULT_CITATION_STYLE
        except Exception:
            style_key = settings.DEFAULT_CITATION_STYLE

        resolved = resolve_citations(paper, style_key, refs)
        body = resolved["body"]
        if include_bibliography and resolved["bibliography"].strip():
            body += "\n\n## Kaynakça\n\n" + resolved["bibliography"]
        if resolved.get("unknown_citekeys"):
            body += ("\n\n> ⚠️ Eşleşmeyen atıf anahtarları: "
                     + ", ".join(resolved["unknown_citekeys"]))
        return body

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
