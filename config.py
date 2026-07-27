"""
Akademik Yazım Asistanı - Yapılandırma
"""
from pydantic_settings import BaseSettings
from typing import Optional
import os


class Settings(BaseSettings):
    # Sunucu
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    DEBUG: bool = True

    # Ollama
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_FIM_MODEL: str = "deepseekr1qwen32:latest"       # FIM destekli hafif model
    OLLAMA_RAG_MODEL: str = "deepseekr1qwen32:latest"          # RAG için yüksek kapasiteli model
    OLLAMA_JUDGE_MODEL: str = "deepseekr1qwen32:latest"        # Kalite kontrol modeli

    # OpenAI-Uyumlu API (isteğe bağlı)
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-4o"

    # RAG
    VECTOR_DB_PATH: str = "./data/vectordb"
    CHUNK_SIZE: int = 512
    CHUNK_OVERLAP: int = 64
    TOP_K: int = 6
    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Kalite Kontrol
    FAITHFULNESS_THRESHOLD: float = 0.85

    # FIM
    FIM_MAX_TOKENS: int = 128
    FIM_TEMPERATURE: float = 0.3
    FIM_DEBOUNCE_MS: int = 300

    # Ajanda
    MAX_PARALLEL_AGENTS: int = 6

    class Config:
        env_file = ".env"


settings = Settings()