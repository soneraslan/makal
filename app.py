"""
Akademik Yazım ve Araştırma Asistanı - Ana Uygulama
Jenni.ai benzeri yerel eş-yazar sistemi
"""
import sys
import asyncio

# Windows + Python 3.10+ için gerekli: ProactorEventLoop yerine SelectorEventLoop kullan
# Bu olmadan uvicorn Windows'ta birkaç istek sonra çöküyor.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
import uvicorn

from backend.api.routes import router
from backend.agents.run_queue import paper_run_queue
from backend.models.model_manager import model_manager, ModelUnavailableError
from backend.projects.run_store import run_store
from config import cors_origins, settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Uygulama başlangıcında Ollama model listesini ön yükle."""
    interrupted = run_store.recover_incomplete()
    if interrupted:
        print(f"[Startup] {interrupted} yarım çalışma kesintiye uğradı olarak kaydedildi.")
    await paper_run_queue.start()
    print("[Startup] Ollama model listesi yükleniyor...")
    try:
        models = await model_manager.list_ollama_models()
        # Cache timestamp'i startup'ta da set et
        import time
        model_manager._ollama_cache_time = time.time()
        print(f"[Startup] Ollama hazır - {len(models)} model: {models[:3]}")
    except Exception as e:
        print(f"[Startup] Ollama bağlanamadı: {e} (devam ediliyor)")
    try:
        yield
    finally:
        await paper_run_queue.stop()


app = FastAPI(
    title="Akademik Yazım Asistanı",
    description="Yerel RAG + FIM tabanlı akademik eş-yazar sistemi",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS Ayarları
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API Route'ları — StaticFiles mount'undan ÖNCE eklenmeli
app.include_router(router)


@app.exception_handler(ModelUnavailableError)
async def model_unavailable(request, exc):
    return JSONResponse(status_code=503, content={
        "detail": str(exc), "code": "model_unavailable", "retryable": True,
    })


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "academic-writer"}


# Frontend Statik Dosyaları — EN SONA mount edilmeli
# Bu sayede /api/... istekleri yukarıdaki router tarafından yakalanır,
# geri kalan her şey (/, /style.css, /app.js vb.) frontend klasöründen sunulur.
frontend_dir = Path(__file__).parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


if __name__ == "__main__":
    uvicorn.run(
        "app:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        timeout_keep_alive=30,
        limit_concurrency=100,
    )
