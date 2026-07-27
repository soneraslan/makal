import unittest
from unittest.mock import patch

from backend.models.fim_engine import FIMEngine
from backend.models.model_manager import ModelManager


class LocalFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_manager_returns_fallback_when_ollama_is_unavailable(self):
        manager = ModelManager()

        with patch.object(manager, "ollama_chat", side_effect=RuntimeError("ollama not available")):
            result = await manager.generate(
                provider="ollama",
                model="llama3:8b",
                messages=[{"role": "user", "content": "Write a short abstract"}],
                temperature=0.2,
                max_tokens=200,
                stream=False,
            )

        self.assertIsInstance(result, str)
        self.assertTrue(result.strip())
        self.assertIn("akademik", result.lower())

    async def test_fim_engine_returns_fallback_when_model_is_unavailable(self):
        engine = FIMEngine()

        with patch("httpx.AsyncClient") as client_cls:
            client = client_cls.return_value.__aenter__.return_value
            client.post.side_effect = RuntimeError("model unavailable")

            result = await engine.complete("Bu çalışma", "ile ilgili tartışma")

        self.assertIsInstance(result, str)
        self.assertTrue(result.strip())
        self.assertIn("akademik", result.lower())


if __name__ == "__main__":
    unittest.main()
