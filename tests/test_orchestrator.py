import asyncio
import unittest
from unittest.mock import patch

from backend.agents.orchestrator import Orchestrator


class OrchestratorTests(unittest.IsolatedAsyncioTestCase):
    async def test_limit_applies_before_agent_execution(self):
        runner = Orchestrator()
        runner.max_parallel = 2
        runner.configure_agents({s: {"model": "fake"} for s in
                                 ("title", "abstract", "introduction", "conclusion")},
                                {"project_id": "isolated"})
        active = peak = 0

        async def execute(context):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return "source-backed draft"

        for agent in runner.agents.values():
            agent.execute = execute
        with patch("backend.agents.orchestrator.retriever.retrieve_index_first", return_value=[]):
            result = await runner.run_all_parallel()
        self.assertEqual(peak, 2)
        self.assertEqual(len(result), 4)

    async def test_simultaneous_runs_keep_their_own_context(self):
        runners = [Orchestrator(), Orchestrator()]
        for index, runner in enumerate(runners):
            runner.configure_agents({"title": {"model": "fake"}}, {"project_id": str(index)})

            async def execute(context):
                await asyncio.sleep(0.01)
                return context["project_id"]

            runner.agents["title"].execute = execute
        with patch("backend.agents.orchestrator.retriever.retrieve_index_first", return_value=[]):
            results = await asyncio.gather(*(r.run_all_parallel() for r in runners))
        self.assertEqual(results, [{"title": "0"}, {"title": "1"}])

    async def test_writer_contract_records_allowed_and_out_of_scope_citekeys(self):
        runner = Orchestrator()
        runner.configure_agents(
            {"introduction": {"model": "fake"}},
            {"project_id": "contracts", "research_topic": "topic", "research_objective": "objective"},
        )

        async def execute(_context):
            return "Geçersiz kaynak [[@Yok2026]] ile iddia."

        runner.agents["introduction"].execute = execute
        chunks = [{"text": "Kanıt", "metadata": {"citekey": "Kaynak2024"}}]
        with patch("backend.agents.orchestrator.retriever.retrieve_index_first", return_value=chunks):
            await runner.run_all_parallel()

        contract = runner.get_contracts()["introduction"]
        self.assertEqual(contract["role"], "writer")
        self.assertEqual(contract["allowed_citekeys"], ["Kaynak2024"])
        self.assertEqual(contract["out_of_scope_citekeys"], ["Yok2026"])
        self.assertEqual(contract["status"], "citation_scope_violation")
