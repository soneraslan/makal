"""Servis sağlayıcı (Ollama / LM Studio / OpenAI / OpenRouter) testleri."""
import unittest
from unittest.mock import patch

from backend.models.model_manager import (
    ModelManager, ModelUnavailableError, _missing_api_key_response,
)
from config import settings


class ProviderConfigTests(unittest.TestCase):
    def test_provider_status_lists_local_and_cloud_providers(self):
        manager = ModelManager()
        status = manager.provider_status()

        self.assertEqual(set(status.keys()), {"ollama", "lmstudio", "openai", "openrouter"})
        self.assertFalse(status["ollama"]["requires_key"])
        self.assertFalse(status["lmstudio"]["requires_key"])
        self.assertTrue(status["lmstudio"]["local"])
        self.assertTrue(status["openai"]["requires_key"])
        self.assertTrue(status["openrouter"]["requires_key"])
        self.assertEqual(status["openrouter"]["env_key"], "OPENROUTER_API_KEY")

    def test_openrouter_defaults_are_openai_compatible(self):
        manager = ModelManager()
        self.assertIn("openrouter.ai", manager.openrouter_url)
        self.assertTrue(manager.openrouter_url.endswith("/api/v1"))

    def test_openrouter_headers_include_referer_and_title(self):
        manager = ModelManager()
        headers = manager._openrouter_headers()
        self.assertIn("HTTP-Referer", headers)
        self.assertIn("X-Title", headers)

    def test_available_models_has_openrouter_bucket(self):
        manager = ModelManager()
        self.assertIn("openrouter", manager._available_models)
        self.assertIn("lmstudio", manager._available_models)

    def test_missing_key_message_names_env_variable(self):
        message = _missing_api_key_response("OpenRouter", "OPENROUTER_API_KEY")
        self.assertIn("OPENROUTER_API_KEY", message)
        self.assertIn("OpenRouter", message)


class ProviderDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_policy_blocks_cloud_provider(self):
        manager = ModelManager()
        with patch.object(settings, "MODEL_POLICY", "local"):
            with self.assertRaisesRegex(ModelUnavailableError, "yalnızca Ollama"):
                await manager.generate(
                    provider="openai", model="test",
                    messages=[{"role": "user", "content": "test"}],
                )

    async def test_local_policy_allows_loopback_lmstudio(self):
        manager = ModelManager()
        captured = {}

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"choices": [{"message": {"content": "Yerel yanıt"}}]}

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, json=None, headers=None):
                captured["url"] = url
                captured["headers"] = headers or {}
                return FakeResponse()

        with patch.object(settings, "MODEL_POLICY", "local"):
            with patch("backend.models.model_manager.httpx.AsyncClient", FakeClient):
                result = await manager.generate(
                    provider="lmstudio", model="loaded-model",
                    messages=[{"role": "user", "content": "test"}],
                )

        self.assertEqual(result, "Yerel yanıt")
        self.assertEqual(captured["url"], "http://127.0.0.1:1234/v1/chat/completions")
        self.assertNotIn("Authorization", captured["headers"])

    async def test_local_policy_rejects_remote_lmstudio_url(self):
        manager = ModelManager()
        manager.lmstudio_url = "http://192.168.1.10:1234/v1"
        with patch.object(settings, "MODEL_POLICY", "local"):
            with self.assertRaisesRegex(ModelUnavailableError, "localhost"):
                await manager.generate(
                    provider="lmstudio", model="loaded-model",
                    messages=[{"role": "user", "content": "test"}],
                )

    async def test_openrouter_without_key_returns_configuration_message(self):
        manager = ModelManager()
        manager.openrouter_key = None

        with self.assertRaisesRegex(ModelUnavailableError, "OPENROUTER_API_KEY"):
            await manager.generate(provider="openrouter", model="test",
                                   messages=[{"role": "user", "content": "test"}])

    async def test_openai_without_key_returns_configuration_error(self):
        manager = ModelManager()
        manager.openai_key = None
        with self.assertRaisesRegex(ModelUnavailableError, "OPENAI_API_KEY"):
            await manager.generate(provider="openai", model="test",
                                   messages=[{"role": "user", "content": "test"}])

    async def test_openrouter_requests_go_to_openrouter_endpoint(self):
        manager = ModelManager()
        manager.openrouter_key = "test-key"

        captured = {}

        class FakeResponse:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {"choices": [{"message": {"content": "Merhaba"}}]}

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, json=None, headers=None):
                captured["url"] = url
                captured["headers"] = headers or {}
                return FakeResponse()

        with patch("backend.models.model_manager.httpx.AsyncClient", FakeClient):
            result = await manager.generate(
                provider="openrouter", model="openai/gpt-4o-mini",
                messages=[{"role": "user", "content": "selam"}],
            )

        self.assertEqual(result, "Merhaba")
        self.assertEqual(captured["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer test-key")
        self.assertIn("HTTP-Referer", captured["headers"])

    async def test_openrouter_model_listing_requires_key(self):
        manager = ModelManager()
        manager.openrouter_key = None
        self.assertEqual(await manager.list_openrouter_models(), [])

    async def test_openrouter_model_listing_parses_ids(self):
        manager = ModelManager()
        manager.openrouter_key = "test-key"

        class FakeResponse:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {"data": [{"id": "openai/gpt-4o-mini"}, {"id": "anthropic/claude-3.5-sonnet"}]}

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, url, headers=None):
                return FakeResponse()

        with patch("backend.models.model_manager.httpx.AsyncClient", FakeClient):
            models = await manager.list_openrouter_models()

        self.assertEqual(models, ["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet"])
        self.assertEqual(manager._available_models["openrouter"], models)

    async def test_lmstudio_model_listing_parses_ids_without_api_key(self):
        manager = ModelManager()

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"data": [{"id": "qwen-local"}, {"id": "llama-local"}]}

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, url, headers=None):
                self.url = url
                return FakeResponse()

        with patch("backend.models.model_manager.httpx.AsyncClient", FakeClient):
            models = await manager.list_lmstudio_models()

        self.assertEqual(models, ["qwen-local", "llama-local"])
        self.assertEqual(manager._available_models["lmstudio"], models)

    async def test_unknown_provider_falls_back_gracefully(self):
        manager = ModelManager()
        with self.assertRaisesRegex(ModelUnavailableError, "bilinmeyen / x"):
            await manager.generate(
                provider="bilinmeyen", model="x",
                messages=[{"role": "user", "content": "test"}],
            )


if __name__ == "__main__":
    unittest.main()
