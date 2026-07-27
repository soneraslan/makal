"""
FastAPI Route'ları - Tüm API uç noktaları.
"""
import os
import uuid
import asyncio
from typing import Dict, List, Optional
from fastapi import APIRouter, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.models.model_manager import model_manager
from backend.models.fim_engine import fim_engine
from backend.models.rag_engine import rag_engine
from backend.agents.orchestrator import orchestrator
from backend.rag.vector_store import vector_store
from backend.rag.document_loader import document_loader
from backend.rag.retriever import retriever
from backend.quality.judge import quality_judge
from backend.prompt.templates import (
    REWRITE_SYSTEM_PROMPT, EXPAND_SYSTEM_PROMPT,
    OUTLINE_SYSTEM_PROMPT, CITATION_FORMATS
)
from config import settings

router = APIRouter()


# ─── Pydantic Modelleri ────────────────────────────────────────────────
class FIMRequest(BaseModel):
    prefix: str
    suffix: str
    model: Optional[str] = None

class GenerateRequest(BaseModel):
    provider: str = "ollama"
    model: str
    messages: List[Dict[str, str]]
    temperature: float = 0.7
    max_tokens: int = 4096
    stream: bool = False

class RAGGenerateRequest(BaseModel):
    query: str
    model: Optional[str] = None
    provider: str = "ollama"
    section_type: str = "general"
    additional_instructions: str = ""
    top_k: int = 6

class PaperGenerateRequest(BaseModel):
    research_topic: str
    research_objective: str
    agent_configs: Dict[str, Dict]  # {"title": {"model": "...", "provider": "..."}}
    additional_notes: str = ""

class RewriteRequest(BaseModel):
    text: str
    model: Optional[str] = None
    provider: str = "ollama"

class ExpandRequest(BaseModel):
    paragraph: str
    model: Optional[str] = None
    provider: str = "ollama"

class OutlineRequest(BaseModel):
    research_topic: str
    research_objective: str
    model: Optional[str] = None
    provider: str = "ollama"

class EvaluateRequest(BaseModel):
    generated_text: str
    model: Optional[str] = None
    provider: str = "ollama"

class EditRegionRequest(BaseModel):
    full_text: str
    start_index: int
    end_index: int
    instruction: str
    model: Optional[str] = None
    provider: str = "ollama"

class CitationFormatRequest(BaseModel):
    text: str
    target_format: str  # apa7, ieee, vancouver, chicago, mla9


# ─── Model Yönetimi ────────────────────────────────────────────────────
@router.get("/api/models")
async def get_models():
    """Mevcut tüm modelleri listeler."""
    models = await model_manager.list_all_models()
    return {
        "models": {
            "ollama": models.get("ollama", []),
            "openai": models.get("openai", [])
        },
        "available": {
            "ollama": bool(models.get("ollama", [])),
            "openai": bool(models.get("openai", []))
        }
    }


@router.get("/api/ollama/status")
async def ollama_status():
    """Ollama'nın yerel durumu ve mevcut modelleri döndürür."""
    models = await model_manager.list_ollama_models()
    return {
        "available": bool(models),
        "base_url": settings.OLLAMA_BASE_URL,
        "models": models,
        "recommended_models": [
            "llama3.2:3b",
            "qwen2.5:3b",
            "phi3:mini",
            "mistral:7b",
            "codellama:7b"
        ]
    }


# ─── FIM Tamamlama ─────────────────────────────────────────────────────
@router.post("/api/fim/complete")
async def fim_complete(req: FIMRequest):
    """İmleç pozisyonuna göre satır içi tamamlama."""
    result = await fim_engine.complete(
        prefix=req.prefix,
        suffix=req.suffix,
        model=req.model
    )
    return {"completion": result}


@router.post("/api/fim/stream")
async def fim_stream(req: FIMRequest):
    """Streaming FIM tamamlama."""
    async def generate():
        async for token in fim_engine.stream_complete(
            prefix=req.prefix,
            suffix=req.suffix,
            model=req.model
        ):
            yield f"data: {token}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# ─── Genel Üretim ──────────────────────────────────────────────────────
@router.post("/api/generate")
async def generate_text(req: GenerateRequest):
    """Genel metin üretimi."""
    if req.stream:
        stream = await model_manager.generate(
            provider=req.provider,
            model=req.model,
            messages=req.messages,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            stream=True
        )
        async def gen():
            async for token in stream:
                yield f"data: {token}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")
    else:
        result = await model_manager.generate(
            provider=req.provider,
            model=req.model,
            messages=req.messages,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            stream=False
        )
        return {"text": result}


# ─── RAG Üretim ────────────────────────────────────────────────────────
@router.post("/api/rag/generate")
async def rag_generate(req: RAGGenerateRequest):
    """RAG tabanlı kanıta dayalı metin üretimi."""
    chunks = retriever.retrieve(req.query, top_k=req.top_k)
    result = await rag_engine.generate_grounded_text(
        query=req.query,
        context_chunks=chunks,
        model=req.model,
        provider=req.provider,
        section_type=req.section_type,
        additional_instructions=req.additional_instructions
    )
    return {
        "text": result,
        "sources_used": len(chunks),
        "chunks": [{"text": c["text"][:200], "metadata": c["metadata"]} for c in chunks]
    }


# ─── Belge Yönetimi ────────────────────────────────────────────────────
@router.post("/api/documents/upload")
async def upload_document(file: UploadFile = File(...)):
    """Akademik belge yükler ve vektör DB'ye ekler."""
    # Geçici kaydet
    upload_dir = "./data/papers"
    os.makedirs(upload_dir, exist_ok=True)
    safe_name = os.path.basename(file.filename or "upload")
    file_path = os.path.join(upload_dir, safe_name)

    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    # Yükle ve chunk'la
    try:
        doc = document_loader.load_file(file_path)
        chunks = document_loader.chunk_document(doc)
        doc_id = str(uuid.uuid4())[:8]
        count = vector_store.add_documents(chunks, doc_id)

        return {
            "status": "success",
            "filename": file.filename,
            "doc_id": doc_id,
            "chunks_added": count,
            "metadata": doc["metadata"]
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/api/documents/stats")
async def document_stats():
    """Veritabanı istatistikleri."""
    return vector_store.get_stats()


@router.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str):
    """Belge siler."""
    vector_store.delete_document(doc_id)
    return {"status": "deleted", "doc_id": doc_id}


# ─── Makale Üretimi (Paralel Ajanlar) ─────────────────────────────────
@router.post("/api/paper/generate")
async def generate_paper(req: PaperGenerateRequest):
    """Tüm bölümleri paralel ajanlarla üretir."""
    research_context = {
        "research_topic": req.research_topic,
        "research_objective": req.research_objective,
        "additional_notes": req.additional_notes
    }

    orchestrator.configure_agents(req.agent_configs, research_context)
    results = await orchestrator.run_all_parallel()

    return {
        "status": "completed",
        "sections": results,
        "full_paper": orchestrator.assemble_paper(),
        "agent_status": orchestrator.get_all_status()
    }


@router.post("/api/paper/generate-section")
async def generate_single_section(
    section_type: str,
    model: str,
    provider: str = "ollama",
    research_topic: str = "",
    research_objective: str = ""
):
    """Tek bir bölüm üretir."""
    from backend.agents.section_agents import SectionAgent

    agent = SectionAgent(
        section_type=section_type,
        model=model,
        provider=provider
    )

    query = f"{research_topic} {research_objective} {section_type}"
    chunks = retriever.retrieve(query, top_k=6)

    context = {
        "research_topic": research_topic,
        "research_objective": research_objective,
        "context_chunks": chunks
    }

    result = await agent.execute(context)
    return {"section": section_type, "text": result}


# ─── Metin Düzenleme Araçları ──────────────────────────────────────────
@router.post("/api/tools/rewrite")
async def rewrite_text(req: RewriteRequest):
    """Akademik üslup iyileştirme."""
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM_PROMPT},
        {"role": "user", "content": f'INPUT TEXT:\n"{req.text}"\n\nREWRITTEN ACADEMIC TEXT:'}
    ]
    result = await model_manager.generate(
        provider=req.provider,
        model=req.model or settings.OLLAMA_RAG_MODEL,
        messages=messages,
        temperature=0.4,
        max_tokens=4096
    )
    return {"rewritten": result}


@router.post("/api/tools/expand")
async def expand_paragraph(req: ExpandRequest):
    """Paragraf genişletme."""
    messages = [
        {"role": "system", "content": EXPAND_SYSTEM_PROMPT},
        {"role": "user", "content": f'INPUT PARAGRAPH:\n"{req.paragraph}"\n\nEXPANDED ACADEMIC PARAGRAPH:'}
    ]
    result = await model_manager.generate(
        provider=req.provider,
        model=req.model or settings.OLLAMA_RAG_MODEL,
        messages=messages,
        temperature=0.5,
        max_tokens=4096
    )
    return {"expanded": result}


@router.post("/api/tools/outline")
async def generate_outline(req: OutlineRequest):
    """Tez cümlesi ve yapılandırılmış taslak."""
    messages = [
        {"role": "system", "content": OUTLINE_SYSTEM_PROMPT},
        {"role": "user", "content": f'RESEARCH TOPIC: "{req.research_topic}"\nPRIMARY OBJECTIVE: "{req.research_objective}"'}
    ]
    result = await model_manager.generate(
        provider=req.provider,
        model=req.model or settings.OLLAMA_RAG_MODEL,
        messages=messages,
        temperature=0.5,
        max_tokens=2048
    )
    return {"outline": result}


# ─── Bölge Bazlı Düzenleme ─────────────────────────────────────────────
@router.post("/api/tools/edit-region")
async def edit_region(req: EditRegionRequest):
    """
    Metnin seçili bölgesini komuta göre düzenler.
    Eski metnin geri kalanına dokunmaz.
    """
    before = req.full_text[:req.start_index]
    selected = req.full_text[req.start_index:req.end_index]
    after = req.full_text[req.end_index:]

    messages = [
        {"role": "system", "content": """You are a precise academic text editor. You will receive a SELECTED REGION of text and an editing instruction. 
RULES:
- Rewrite ONLY the selected region according to the instruction.
- Do NOT modify, reference, or repeat the surrounding text.
- Maintain academic tone and existing citation format.
- Output ONLY the replacement text for the selected region."""},
        {"role": "user", "content": f"""SURROUNDING CONTEXT (do not modify):
...{before[-200:]}[SELECTED REGION START]{selected}[SELECTED REGION END]{after[:200]}...

INSTRUCTION: {req.instruction}

SELECTED REGION TO REWRITE:
"{selected}"

REPLACEMENT TEXT:"""}
    ]

    result = await model_manager.generate(
        provider=req.provider,
        model=req.model or settings.OLLAMA_RAG_MODEL,
        messages=messages,
        temperature=0.4,
        max_tokens=2048
    )

    # Yeni tam metin
    new_full_text = before + result + after

    return {
        "replacement": result,
        "full_text": new_full_text,
        "original_selected": selected
    }


# ─── Kalite Kontrol ────────────────────────────────────────────────────
@router.post("/api/quality/evaluate")
async def evaluate_text(req: EvaluateRequest):
    """Üretilen metni değerlendirir."""
    # Metindeki alıntılardan ilgili chunk'ları bul
    chunks = retriever.retrieve(req.generated_text[:500], top_k=8)

    evaluation = await quality_judge.evaluate(
        generated_text=req.generated_text,
        context_chunks=chunks,
        model=req.model,
        provider=req.provider
    )
    return evaluation


@router.post("/api/quality/auto-revise")
async def auto_revise(req: EvaluateRequest):
    """Otomatik revizyon."""
    chunks = retriever.retrieve(req.generated_text[:500], top_k=8)

    evaluation = await quality_judge.evaluate(
        generated_text=req.generated_text,
        context_chunks=chunks,
        model=req.model,
        provider=req.provider
    )

    if not evaluation.get("passed", True):
        revised = await quality_judge.auto_revise(
            generated_text=req.generated_text,
            evaluation=evaluation,
            context_chunks=chunks,
            model=req.model,
            provider=req.provider
        )
        return {"revised": True, "text": revised, "evaluation": evaluation}

    return {"revised": False, "text": req.generated_text, "evaluation": evaluation}


# ─── Alıntı Formatı Dönüşüm ────────────────────────────────────────────
@router.post("/api/citations/reformat")
async def reformat_citations(req: CitationFormatRequest):
    """Alıntı formatını dönüştürür (APA7, IEEE, Vancouver, vb.)."""
    messages = [
        {"role": "system", "content": f"""You are a citation format converter. Convert ALL inline citations in the text to {req.target_format.upper()} format.

FORMAT TEMPLATE: {CITATION_FORMATS.get(req.target_format, '')}

RULES:
- Convert every citation to the target format.
- Do not alter any non-citation text.
- Maintain the academic content exactly as-is.
- Output ONLY the converted text."""},
        {"role": "user", "content": req.text}
    ]

    result = await model_manager.generate(
        provider="ollama",
        model=settings.OLLAMA_RAG_MODEL,
        messages=messages,
        temperature=0.1,
        max_tokens=4096
    )
    return {"converted_text": result, "format": req.target_format}


# ─── WebSocket: Gerçek Zamanlı FIM ────────────────────────────────────
@router.websocket("/ws/fim")
async def websocket_fim(websocket: WebSocket):
    """WebSocket üzerinden gerçek zamanlı FIM tamamlama."""
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_json()
            prefix = data.get("prefix", "")
            suffix = data.get("suffix", "")
            model = data.get("model", None)

            completion = await fim_engine.complete(prefix, suffix, model)
            await websocket.send_json({"completion": completion})
    except WebSocketDisconnect:
        pass