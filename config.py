"""
Akademik Yazım Asistanı - Yapılandırma
"""
from pydantic_settings import BaseSettings
from typing import List, Optional
import os


class Settings(BaseSettings):
    # Sunucu
    # Tek kullanıcılı yerel sürüm dış ağa varsayılan olarak açılmaz.
    # Ağ üzerinden paylaşım, ileride erişim denetimiyle açıkça etkinleştirilmelidir.
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    DEBUG: bool = True
    CORS_ORIGINS: str = "http://127.0.0.1:8000,http://localhost:8000"

    # Ollama
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_FIM_MODEL: str = "deepseekr1qwen32:latest"       # FIM destekli hafif model
    OLLAMA_RAG_MODEL: str = "deepseekr1qwen32:latest"          # RAG için yüksek kapasiteli model
    OLLAMA_JUDGE_MODEL: str = "deepseekr1qwen32:latest"        # Kalite kontrol modeli
    MODEL_POLICY: str = "hybrid"  # local | hybrid | cloud

    # LM Studio (yerel OpenAI-uyumlu sunucu). Varsayılan adres LM Studio'nun
    # Local Server ekranındaki standart /v1 uç noktasıdır.
    LMSTUDIO_BASE_URL: str = "http://127.0.0.1:1234/v1"
    LMSTUDIO_MODEL: str = "local-model"

    # OpenAI-Uyumlu API (isteğe bağlı)
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-4o"

    # OpenRouter (OpenAI-uyumlu; çoklu model erişimi)
    OPENROUTER_API_KEY: Optional[str] = None
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_MODEL: str = "openai/gpt-4o-mini"
    OPENROUTER_REFERER: str = "http://localhost:8000"   # OpenRouter sıralama başlığı
    OPENROUTER_TITLE: str = "Akademik Yazim Asistani"

    # RAG
    VECTOR_DB_PATH: str = "./data/vectordb"
    CHUNK_SIZE: int = 512
    CHUNK_OVERLAP: int = 64
    TOP_K: int = 6
    EMBEDDING_MODEL: str = "mxbai-embed-large:335m"

    # ─── Proje / Kasa (Vault) ──────────────────────────────────────────
    # Her makale kendi izole çalışma alanında tutulur (data/projects/<id>).
    PROJECTS_ROOT: str = "./data/projects"
    DEFAULT_PROJECT_ID: str = "default"
    MAX_OPEN_VECTOR_DBS: int = 2          # Aynı anda açık tutulacak kasa sayısı (LRU)

    # Kasa dokümanları (Obsidian uyumlu MD notları) chunk ayarları
    VAULT_CHUNK_SIZE: int = 300
    VAULT_CHUNK_OVERLAP: int = 50

    # PDF OCR (Tesseract + PyMuPDF, optional at runtime)
    OCR_ENABLED: bool = True
    OCR_LANG: str = "tur+eng"
    OCR_DPI: int = 180

    # Embedding arka uç: ollama | auto | sentence-transformers | hashing
    # Ollama, yerel mxbai-embed-large modelini kullanır.
    EMBEDDER_BACKEND: str = "ollama"

    # ─── Referans Formatı ──────────────────────────────────────────────
    DEFAULT_CITATION_STYLE: str = "ieee"
    DEFAULT_TARGET_JOURNAL: str = ""

    # ─── İnsansı Yazım Stili ───────────────────────────────────────────
    DEFAULT_STYLE_PROFILE: str = "technical_engineering"
    DEFAULT_HUMANIZE_STRENGTH: str = "balanced"   # light | balanced | strong

    # ─── Hakemlik / Değerlendirme ──────────────────────────────────────
    MAX_REVISION_ROUNDS: int = 3
    DEFAULT_REVIEW_PERSONAS: str = "methodology,domain,skeptic,editor,language,citation"

    # Kalite Kontrol
    FAITHFULNESS_THRESHOLD: float = 0.85
    STYLE_TRACE_THRESHOLD: float = 45.0   # AI izi skoru bu değerin altında olmalı

    # FIM
    FIM_MAX_TOKENS: int = 128
    FIM_TEMPERATURE: float = 0.3
    FIM_DEBOUNCE_MS: int = 300

    # Ajanda
    MAX_PARALLEL_AGENTS: int = 6
    # Aynı anda kaç tam makale üretiminin çalışacağı. Her üretim kendi içinde
    # MAX_PARALLEL_AGENTS kadar bölüm açabildiğinden, yerel modeller için 1
    # güvenli varsayılandır; ek istekler kalıcı çalıştırma kuyruğunda bekler.
    MAX_PARALLEL_PAPER_RUNS: int = 1
    PAPER_RUN_MAX_RETRIES: int = 1
    PAPER_RUN_RETRY_DELAY_SECONDS: float = 0.5

    class Config:
        env_file = ".env"


settings = Settings()


def cors_origins() -> List[str]:
    """Virgülle ayrılmış yerel arayüz kökenlerini güvenli listeye çevirir."""
    return [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]
