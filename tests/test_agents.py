import unittest
from unittest.mock import AsyncMock, patch

from backend.agents.section_agents import SectionAgent
from backend.agents.method_agent import method_design_agent


class SectionAgentOutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_output_uses_single_user_turn_for_expansion(self):
        agent = SectionAgent("introduction", "test-model")
        short = "Kısa taslak."
        complete = "\n\n".join(
            " ".join(["Kaynaklara dayalı kapsamlı paragraf."] * 24)
            for _ in range(4)
        )
        calls = []

        async def generate(**kwargs):
            calls.append(kwargs)
            return short if len(calls) == 1 else complete

        context = {
            "research_topic": "Malzeme davranışı",
            "research_objective": "Mekanizmayı incelemek",
            "language": "tr",
            "context_chunks": [{
                "text": "Deneysel bulgular ve mekanizma açıklaması.",
                "metadata": {"citekey": "Test2024", "title": "Test", "year": "2024"},
            }],
            "max_tokens": 4096,
        }

        with patch("backend.agents.base_agent.model_manager.generate", new=AsyncMock(side_effect=generate)):
            result = await agent.execute(context)

        self.assertEqual(result, complete)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(calls[1]["messages"]), 2)
        self.assertEqual(calls[1]["messages"][0]["role"], "system")
        self.assertEqual(calls[1]["messages"][1]["role"], "user")
        self.assertIn("MANDATORY REVISION", calls[1]["messages"][1]["content"])
        self.assertGreaterEqual(calls[1]["max_tokens"], 8192)


class MethodDesignAgentTests(unittest.TestCase):
    def test_review_exposes_missing_design_fields_without_inventing_data(self):
        report = method_design_agent.review(
            research_topic="Çelik numunelerinde ısıl işlem",
            research_objective="Mikroyapı değişimini incelemek",
            design="Deneysel tasarımda iki grup numune ısıl işleme alınacak; sertlik ölçülecek.",
        )
        self.assertEqual(report["method"], "deterministic_design_coverage_check")
        statuses = {item["area"]: item["status"] for item in report["checklist"]}
        self.assertEqual(statuses["Araştırma deseni"], "described")
        self.assertEqual(statuses["Ölçüm ve değişkenler"], "described")
        self.assertEqual(statuses["Analiz planı"], "needs_clarification")
        self.assertNotIn("sonuç", report["markdown"].lower())


if __name__ == "__main__":
    unittest.main()
