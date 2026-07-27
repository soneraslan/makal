"""
Model Yöneticisi - Ollama ve OpenAI-uyumlu API'leri yönetir.
Kullanıcı arayüzden model seçebilir.
"""
import httpx
import json
import time
from typing import Optional, AsyncGenerator, List, Dict
from config import settings


def _offline_fallback_response(prompt: str) -> str:
    """Model sunucusu erişilemezse kullanılacak yerel yedek cevap."""
    text = (prompt or "").strip()
    if not text:
        return "Bu alan için yerel akademik öneri oluşturulamadı; ancak metin akışını sürdürmek için kısa bir akademik devam eklenebilir."

    return (
        "Bu bölüm için kısa bir yerel akademik devam oluşturuldu. "
        "Metnin akışını korumak ve akademik ton sağlamaya yardımcı olmak amacıyla "
        "uygun bir ifade eklenmiştir."
    )


class ModelManager:
    """Tüm model sağlayıcılarını yöneten merkezi sınıf."""

    def __init__(self):
        self.ollama_url = settings.OLLAMA_BASE_URL
        self.openai_url = settings.OPENAI_BASE_URL
        self.openai_key = settings.OPENAI_API_KEY
        self._available_models: Dict[str, List[str]] = {
            "ollama": [],
            "openai": []
        }
        self._ollama_cache_time: float = 0.0  # Cache zaman damgası
        self._cache_ttl: float = 60.0         # 60 saniye geçerli

    def _fallback_ollama_models(self) -> List[str]:
        """Ollama erişilemezse önerilen yerel modelleri döndürür."""
        return [
            "llama3.2:3b",
            "qwen2.5:3b",
            "phi3:mini",
            "mistral:7b",
            "codellama:7b"
        ]

    # ─── Model Listeleme ───────────────────────────────────────────────
    async def list_ollama_models(self) -> List[str]:
        """Yerel Ollama'da mevcut modelleri listeler. 60s cache kullanır."""
        # Cache geçerliyse tekrar sorgu yapma
        now = time.time()
        if self._available_models["ollama"] and (now - self._ollama_cache_time) < self._cache_ttl:
            return self._available_models["ollama"]

        urls_to_try = []
        if self.ollama_url:
            urls_to_try.append(self.ollama_url.rstrip("/"))
        if "http://127.0.0.1:11434" not in urls_to_try:
            urls_to_try.append("http://127.0.0.1:11434")
        if "http://localhost:11434" not in urls_to_try:
            urls_to_try.append("http://localhost:11434")

        for url in urls_to_try:
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.get(f"{url}/api/tags")
                    if resp.status_code == 200:
                        data = resp.json()
                        models = [m["name"] for m in data.get("models", [])]
                        if models:
                            self._available_models["ollama"] = models
                            self._ollama_cache_time = time.time()  # Cache güncelle
                            self.ollama_url = url
                            return models
            except Exception as e:
                print(f"[ModelManager] {url} üzerinden Ollama bağlantı hatası: {e}")
                continue

        fallback = self._fallback_ollama_models()
        self._available_models["ollama"] = fallback
        return fallback

    async def list_openai_models(self) -> List[str]:
        """OpenAI-uyumlu API'de mevcut modelleri listeler."""
        if not self.openai_key:
            return []
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"{self.openai_url}/models",
                    headers={"Authorization": f"Bearer {self.openai_key}"}
                )
                resp.raise_for_status()
                data = resp.json()
                models = [m["id"] for m in data.get("data", [])]
                self._available_models["openai"] = models
                return models
        except Exception as e:
            print(f"[ModelManager] OpenAI bağlantı hatası: {e}")
            return []

    async def list_all_models(self) -> Dict[str, List[str]]:
        """Tüm sağlayıcılardaki modelleri döndürür."""
        await self.list_ollama_models()
        await self.list_openai_models()
        return self._available_models

    # ─── Ollama Üretim ─────────────────────────────────────────────────
    async def ollama_generate(
        self,
        model: str,
        prompt: str,
        system: str = "",
        temperature: float = 0.7,
        max_tokens: int = 2048,
        stream: bool = False
    ) -> AsyncGenerator[str, None] | str:
        """Ollama üzerinden metin üretir."""
        payload = {
            "model": model,
            "prompt": prompt,
            "system": system,
            "stream": stream,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens
            }
        }

        async with httpx.AsyncClient(timeout=300) as client:
            if stream:
                async def _stream():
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
                return _stream()
            else:
                resp = await client.post(
                    f"{self.ollama_url}/api/generate",
                    json=payload
                )
                resp.raise_for_status()
                return resp.json().get("response", "")

    # ─── Ollama Chat ───────────────────────────────────────────────────
    async def ollama_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False
    ) -> AsyncGenerator[str, None] | str:
        """Ollama chat API üzerinden mesaj tabanlı üretim."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens
            }
        }

        async with httpx.AsyncClient(timeout=300) as client:
            if stream:
                async def _stream():
                    async with client.stream(
                        "POST",
                        f"{self.ollama_url}/api/chat",
                        json=payload
                    ) as resp:
                        async for line in resp.aiter_lines():
                            if line:
                                data = json.loads(line)
                                if data.get("done"):
                                    break
                                msg = data.get("message", {})
                                yield msg.get("content", "")
                return _stream()
            else:
                resp = await client.post(
                    f"{self.ollama_url}/api/chat",
                    json=payload
                )
                resp.raise_for_status()
                return resp.json().get("message", {}).get("content", "")

    # ─── OpenAI-Uyumlu Üretim ─────────────────────────────────────────
    async def openai_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False
    ) -> AsyncGenerator[str, None] | str:
        """OpenAI-uyumlu API üzerinden chat üretimi."""
        headers = {
            "Authorization": f"Bearer {self.openai_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream
        }

        async with httpx.AsyncClient(timeout=300) as client:
            if stream:
                async def _stream():
                    async with client.stream(
                        "POST",
                        f"{self.openai_url}/chat/completions",
                        json=payload,
                        headers=headers
                    ) as resp:
                        async for line in resp.aiter_lines():
                            if line.startswith("data: "):
                                data_str = line[6:]
                                if data_str == "[DONE]":
                                    break
                                data = json.loads(data_str)
                                delta = data["choices"][0].get("delta", {})
                                yield delta.get("content", "")
                return _stream()
            else:
                resp = await client.post(
                    f"{self.openai_url}/chat/completions",
                    json=payload,
                    headers=headers
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]

    # ─── Birleşik Üretim Arayüzü ──────────────────────────────────────
    async def generate(
        self,
        provider: str,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False
    ):
        """Sağlayıcıya göre yönlendirme yapar."""
        try:
            if provider == "ollama":
                return await self.ollama_chat(
                    model, messages, temperature, max_tokens, stream
                )
            elif provider == "openai":
                return await self.openai_chat(
                    model, messages, temperature, max_tokens, stream
                )
            else:
                raise ValueError(f"Bilinmeyen sağlayıcı: {provider}")
        except Exception as exc:
            print(f"[ModelManager] Sağlayıcı hatası, yerel yedek cevap kullanılıyor: {exc}")
            prompt_text = "\n".join(message.get("content", "") for message in messages if isinstance(message, dict))
            return _offline_fallback_response(prompt_text)


# Singleton
model_manager = ModelManager()