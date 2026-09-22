"""
Model Yöneticisi - Ollama ve OpenAI-uyumlu API'leri yönetir.
Kullanıcı arayüzden model seçebilir.
"""
import httpx
import json
import time
from urllib.parse import urlparse
from typing import Optional, AsyncGenerator, List, Dict
from config import settings


class ModelUnavailableError(RuntimeError):
    """A provider failure, never manuscript content.

    ``retryable`` yalnızca kısa süreli model/bağlantı sorunları için kullanılır;
    eksik anahtar veya çalışma politikası gibi yapılandırma sorunları yeniden
    denenmez.
    """

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


def _missing_api_key_response(provider_label: str, env_key: str) -> str:
    """
    API anahtarı tanımlı olmayan bulut sağlayıcı için açıklayıcı mesaj.

    Sessizce yedek akademik metin döndürmek yanıltıcı olurdu; kullanıcı bunun
    bir üretim sonucu değil yapılandırma eksiği olduğunu görmeli.
    """
    return (
        f"[{provider_label} yapılandırılmadı] Bu sağlayıcı için API anahtarı "
        f"tanımlı değil. `.env` dosyasına `{env_key}=...` ekleyip sunucuyu "
        f"yeniden başlatın ya da sağlayıcı olarak 'Ollama (Yerel)' seçin."
    )


class ModelManager:
    """Tüm model sağlayıcılarını yöneten merkezi sınıf."""

    def __init__(self):
        self.ollama_url = settings.OLLAMA_BASE_URL
        self.lmstudio_url = settings.LMSTUDIO_BASE_URL
        self.lmstudio_model = settings.LMSTUDIO_MODEL
        self.openai_url = settings.OPENAI_BASE_URL
        self.openai_key = settings.OPENAI_API_KEY
        self.openrouter_url = settings.OPENROUTER_BASE_URL
        self.openrouter_key = settings.OPENROUTER_API_KEY
        self.openrouter_referer = settings.OPENROUTER_REFERER
        self.openrouter_title = settings.OPENROUTER_TITLE
        self._available_models: Dict[str, List[str]] = {
            "ollama": [],
            "lmstudio": [],
            "openai": [],
            "openrouter": [],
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

    async def list_lmstudio_models(self) -> List[str]:
        """LM Studio'nun yerel OpenAI-uyumlu model listesini alır.

        LM Studio API anahtarı gerektirmez. URL'nin erişilebilir olması tek
        başına yerel olduğu anlamına gelmez; ``local`` politika kontrolü bunu
        ayrıca loopback adresiyle sınırlar.
        """
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.lmstudio_url.rstrip('/')}/models")
                resp.raise_for_status()
                data = resp.json()
                models = [item["id"] for item in data.get("data", []) if item.get("id")]
                self._available_models["lmstudio"] = models
                return models
        except Exception as e:
            print(f"[ModelManager] LM Studio bağlantı hatası: {e}")
            return []

    async def list_all_models(self) -> Dict[str, List[str]]:
        """Tüm sağlayıcılardaki modelleri döndürür."""
        await self.list_ollama_models()
        await self.list_lmstudio_models()
        await self.list_openai_models()
        await self.list_openrouter_models()
        return self._available_models

    async def list_openrouter_models(self) -> List[str]:
        """
        OpenRouter üzerinde erişilebilen modelleri listeler.
        Anahtar yoksa boş liste döner (arayüz sağlayıcıyı 'yapılandırılmadı'
        olarak işaretler).
        """
        if not self.openrouter_key:
            return []

        try:
            headers = {"Authorization": f"Bearer {self.openrouter_key}"}
            headers.update(self._openrouter_headers())
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(f"{self.openrouter_url}/models", headers=headers)
                resp.raise_for_status()
                data = resp.json()
                models = [m["id"] for m in data.get("data", [])]
                self._available_models["openrouter"] = models
                return models
        except Exception as e:
            print(f"[ModelManager] OpenRouter bağlantı hatası: {e}")
            return []

    def _openrouter_headers(self) -> Dict[str, str]:
        """OpenRouter'ın önerdiği tanıtım başlıkları."""
        return {
            "HTTP-Referer": self.openrouter_referer or "http://localhost:8000",
            "X-Title": self.openrouter_title or "Akademik Yazim Asistani",
        }

    def provider_status(self) -> Dict[str, Dict]:
        """Sağlayıcıların yapılandırma durumunu döndürür (arayüz için)."""
        return {
            "ollama": {
                "label": "Ollama (Yerel)",
                "configured": True,
                "requires_key": False,
                "model_count": len(self._available_models.get("ollama", [])),
                "base_url": self.ollama_url,
            },
            "lmstudio": {
                "label": "LM Studio (Yerel)",
                "configured": bool(self.lmstudio_url),
                "requires_key": False,
                "model_count": len(self._available_models.get("lmstudio", [])),
                "base_url": self.lmstudio_url,
                "local": True,
            },
            "openai": {
                "label": "OpenAI API",
                "configured": bool(self.openai_key),
                "requires_key": True,
                "model_count": len(self._available_models.get("openai", [])),
                "base_url": self.openai_url,
                "env_key": "OPENAI_API_KEY",
            },
            "openrouter": {
                "label": "OpenRouter",
                "configured": bool(self.openrouter_key),
                "requires_key": True,
                "model_count": len(self._available_models.get("openrouter", [])),
                "base_url": self.openrouter_url,
                "env_key": "OPENROUTER_API_KEY",
            },
        }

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

    # ─── OpenAI-Uyumlu Üretim (OpenAI / OpenRouter ...) ──────────────
    async def _openai_compatible_chat(
        self,
        base_url: str,
        api_key: Optional[str],
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> AsyncGenerator[str, None] | str:
        """
        OpenAI-uyumlu tüm sağlayıcılar için ortak chat çağrısı.
        OpenAI ve OpenRouter bu uç nokta şemasını paylaşır.
        """
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        headers.update(extra_headers or {})

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        endpoint = f"{base_url.rstrip('/')}/chat/completions"

        async with httpx.AsyncClient(timeout=300) as client:
            if stream:
                async def _stream():
                    async with client.stream(
                        "POST", endpoint, json=payload, headers=headers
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
                resp = await client.post(endpoint, json=payload, headers=headers)
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]

    async def openai_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False
    ) -> AsyncGenerator[str, None] | str:
        """OpenAI API üzerinden chat üretimi."""
        return await self._openai_compatible_chat(
            base_url=self.openai_url, api_key=self.openai_key, model=model,
            messages=messages, temperature=temperature, max_tokens=max_tokens,
            stream=stream,
        )

    async def openrouter_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False
    ) -> AsyncGenerator[str, None] | str:
        """OpenRouter üzerinden chat üretimi (OpenAI-uyumlu, ek başlıklarla)."""
        return await self._openai_compatible_chat(
            base_url=self.openrouter_url, api_key=self.openrouter_key, model=model,
            messages=messages, temperature=temperature, max_tokens=max_tokens,
            stream=stream, extra_headers=self._openrouter_headers(),
        )

    async def lmstudio_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        stream: bool = False,
    ) -> AsyncGenerator[str, None] | str:
        """LM Studio Local Server üzerinden OpenAI biçiminde üretim yapar."""
        return await self._openai_compatible_chat(
            base_url=self.lmstudio_url, api_key=None, model=model,
            messages=messages, temperature=temperature, max_tokens=max_tokens,
            stream=stream,
        )

    @staticmethod
    def _is_loopback_url(url: str) -> bool:
        """Yerel modda yalnızca bu makinedeki LM Studio'ya izin verir."""
        try:
            host = (urlparse(url).hostname or "").lower()
        except (TypeError, ValueError):
            return False
        return host in {"localhost", "127.0.0.1", "::1"}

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
        """
        Sağlayıcıya göre yönlendirme yapar.

        Desteklenen sağlayıcılar: ollama, lmstudio (yerel), openai, openrouter.
        Anahtarı tanımlı olmayan bulut sağlayıcı için yedek akademik metin
        yerine açıklayıcı bir yapılandırma mesajı döndürülür.
        """
        provider = (provider or "ollama").strip().lower()
        policy = (getattr(settings, "MODEL_POLICY", "hybrid") or "hybrid").lower()
        local_provider = provider in {"ollama", "lmstudio"}
        if policy == "local" and not local_provider:
            raise ModelUnavailableError(
                "Yerel çalışma politikası etkin: yalnızca Ollama veya yerel LM Studio kullanılabilir.",
                retryable=False,
            )
        if policy == "local" and provider == "lmstudio" and not self._is_loopback_url(self.lmstudio_url):
            raise ModelUnavailableError(
                "Yerel çalışma politikası etkin: LM Studio adresi localhost veya 127.0.0.1 olmalı.",
                retryable=False,
            )
        if policy == "cloud" and local_provider:
            raise ModelUnavailableError(
                "Bulut çalışma politikası etkin: yerel Ollama ve LM Studio kullanılamaz.",
                retryable=False,
            )

        if provider == "openai" and not self.openai_key:
            raise ModelUnavailableError(
                _missing_api_key_response("OpenAI", "OPENAI_API_KEY"), retryable=False
            )
        if provider == "openrouter" and not self.openrouter_key:
            raise ModelUnavailableError(
                _missing_api_key_response("OpenRouter", "OPENROUTER_API_KEY"), retryable=False
            )

        try:
            if provider == "ollama":
                return await self.ollama_chat(
                    model, messages, temperature, max_tokens, stream
                )
            elif provider == "lmstudio":
                return await self.lmstudio_chat(
                    model, messages, temperature, max_tokens, stream
                )
            elif provider == "openai":
                return await self.openai_chat(
                    model, messages, temperature, max_tokens, stream
                )
            elif provider == "openrouter":
                return await self.openrouter_chat(
                    model, messages, temperature, max_tokens, stream
                )
            else:
                raise ValueError(f"Bilinmeyen sağlayıcı: {provider}")
        except Exception as exc:
            raise ModelUnavailableError(
                f"{provider} / {model} üretimi başarısız. Bağlantıyı ve modeli kontrol edip yeniden deneyin."
            ) from exc



# Singleton
model_manager = ModelManager()
