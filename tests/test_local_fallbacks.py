import unittest
from unittest.mock import patch

from backend.models.fim_engine import FIMEngine
from backend.models.model_manager import ModelManager, ModelUnavailableError


class LocalFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_manager_returns_fallback_when_ollama_is_unavailable(self):
        manager = ModelManager()

        with patch.object(manager, "ollama_chat", side_effect=RuntimeError("offline")), \
             patch.object(manager, "list_ollama_models") as list_models:
            with self.assertRaises(ModelUnavailableError):
                await manager.generate(provider="ollama", model="test", messages=[])
            list_models.assert_not_called()

    async def test_fim_engine_returns_fallback_when_model_is_unavailable(self):
        engine = FIMEngine()

        with patch("httpx.AsyncClient") as client_cls:
            client = client_cls.return_value.__aenter__.return_value
            client.post.side_effect = RuntimeError("model unavailable")

            result = await engine.complete("Bu çalışma", "ile ilgili tartışma")

        self.assertIsInstance(result, str)
        self.assertEqual(result, "")


if __name__ == "__main__":
    unittest.main()
