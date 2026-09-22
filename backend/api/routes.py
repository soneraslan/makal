"""
FastAPI Route'ları - Tüm API uç noktaları.
"""
import os
import uuid
import asyncio
import difflib
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import APIRouter, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from backend.models.model_manager import model_manager
from backend.models.fim_engine import fim_engine
from backend.models.rag_engine import rag_engine
from backend.agents.orchestrator import Orchestrator
from backend.agents.run_queue import paper_run_queue
from backend.agents.literature_agent import literature_matrix_agent
from backend.agents.method_agent import method_design_agent
from backend.agents.contracts import reviewer_contract
from backend.rag.vector_store import vector_store
from backend.rag.document_loader import document_loader
from backend.rag.retriever import retriever
from backend.quality.judge import quality_judge
from backend.projects.project_store import project_store
from backend.projects.run_store import run_store
from backend.projects.vault import vault_manager
from backend.projects.document_model import document_model_store
from backend.citations import extractor
from backend.citations.reference_store import reference_store
from backend.citations.styles import (
    CITEKEY_TOKEN, list_styles, resolve_citations, format_bibliography, is_numbered,
)
from backend.citations.audit import (
    audit_citations, audit_claim_support, cited_claims, semantic_claim_review,
)
from backend.citations.verification import (
    BibliographicServiceUnavailable, crossref_client,
)
from backend.style.profiles import list_profiles, get_profile
from backend.style.detector import analyze_style
from backend.style.humanizer import humanize
from backend.review import reviewer_panel, revision_engine
from backend.review.reviewer_panel import list_personas, run_panel, save_report, load_report
from backend.review.revision_engine import (
    revision_round, apply_items, recheck, save_draft, read_draft,
    save_version, list_versions, read_version,
)
from backend.review.preview_store import review_preview_store
from backend.export.exporters import export_project
from backend.rag.embedder import embedder_info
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
    project_id: Optional[str] = None
    use_index_first: bool = True

class PaperGenerateRequest(BaseModel):
    research_topic: str
    research_objective: str
    agent_configs: Dict[str, Dict]  # {"title": {"model": "...", "provider": "..."}}
    fim_model: Optional[str] = None
    additional_notes: str = ""
    project_id: Optional[str] = None
    resolve_citations: bool = True

class RewriteRequest(BaseModel):
    text: str
    model: Optional[str] = None
    provider: str = "ollama"
    instructions: str = ""

class ExpandRequest(BaseModel):
    paragraph: str
    model: Optional[str] = None
    provider: str = "ollama"
    instructions: str = ""

class OutlineRequest(BaseModel):
    research_topic: str
    research_objective: str
    model: Optional[str] = None
    provider: str = "ollama"

class EvaluateRequest(BaseModel):
    generated_text: str
    model: Optional[str] = None
    provider: str = "ollama"
    project_id: Optional[str] = None
    semantic_review: bool = False

class EditRegionRequest(BaseModel):
    full_text: str
    start_index: int
    end_index: int
    instruction: str
    model: Optional[str] = None
    provider: str = "ollama"
    project_id: Optional[str] = None

class CitationFormatRequest(BaseModel):
    text: str
    # Boş bırakılırsa kasanın seçili referans formatı kullanılır.
    target_format: Optional[str] = None
    project_id: Optional[str] = None
    include_bibliography: bool = True


class ModelPolicyRequest(BaseModel):
    policy: str


class MethodReviewRequest(BaseModel):
    research_topic: str = ""
    research_objective: str = ""
    design: str = ""


# ─── Model Yönetimi ────────────────────────────────────────────────────
@router.get("/api/models")
async def get_models():
    """Mevcut tüm modelleri ve sağlayıcı durumlarını listeler."""
    models = await model_manager.list_all_models()
    return {
        "models": {
            "ollama": models.get("ollama", []),
            "lmstudio": models.get("lmstudio", []),
            "openai": models.get("openai", []),
            "openrouter": models.get("openrouter", []),
        },
        "available": {
            "ollama": bool(models.get("ollama", [])),
            "lmstudio": bool(models.get("lmstudio", [])),
            "openai": bool(models.get("openai", [])),
            "openrouter": bool(models.get("openrouter", [])),
        },
        "providers": model_manager.provider_status(),
        "default_model": settings.OLLAMA_RAG_MODEL,
    }


@router.get("/api/providers")
async def get_providers():
    """
    Seçilebilir servis sağlayıcıları listeler (Ollama, LM Studio, OpenAI, OpenRouter).

    `configured: false` olan sağlayıcılar için arayüz, anahtarın `.env`
    dosyasında tanımlanması gerektiğini gösterir.
    """
    return {
        "providers": model_manager.provider_status(),
        "active": "ollama",
        "policy": settings.MODEL_POLICY,
    }


@router.get("/api/settings/model-policy")
async def get_model_policy():
    return {"policy": settings.MODEL_POLICY}


@router.post("/api/settings/model-policy")
async def set_model_policy(req: ModelPolicyRequest):
    policy = (req.policy or "").strip().lower()
    if policy not in {"local", "hybrid", "cloud"}:
        raise HTTPException(status_code=400, detail="Politika local, hybrid veya cloud olmalı")
    settings.MODEL_POLICY = policy
    return {"status": "updated", "policy": policy}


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
    """
    RAG tabanlı kanıta dayalı metin üretimi.
    Kaynaklar kasadan gelir; atıflar `[[@CiteKey]]` jetonu olarak üretilip
    kasanın seçili dergi formatına deterministik olarak çevrilir.
    """
    pid = vector_store.resolve_project(req.project_id)

    if req.use_index_first:
        chunks = retriever.retrieve_index_first(req.query, project_id=pid, top_k=req.top_k)
    else:
        chunks = retriever.retrieve(req.query, top_k=req.top_k, project_id=pid)

    meta = project_store.get_project(pid)

    result = await rag_engine.generate_grounded_text(
        query=req.query,
        context_chunks=chunks,
        model=req.model,
        provider=req.provider,
        section_type=req.section_type,
        additional_instructions=(
            f"{req.additional_instructions}\n"
            "Cite ONLY with [[@CiteKey]] tokens copied from the chunk metadata. "
            "Write in the manuscript language and vary sentence length."
        ).strip(),
    )

    refs = reference_store.load(pid)
    resolved = resolve_citations(
        result, meta.get("citation_style"), refs, include_all_references=False
    )

    return {
        "text": resolved["body"],
        "raw_text": result,
        "bibliography": resolved["bibliography"],
        "entries": resolved["entries"],
        "citation_style": resolved["style"],
        "citation_style_label": resolved["style_label"],
        "unknown_citekeys": resolved["unknown_citekeys"],
        "project_id": pid,
        "sources_used": len(chunks),
        "chunks": [
            {"text": c["text"][:200], "metadata": c["metadata"]} for c in chunks
        ],
    }


# ─── Belge Yönetimi (Kasa Bazlı) ───────────────────────────────────────
@router.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    project_id: Optional[str] = None,
    enrich_metadata: bool = False,
    model: Optional[str] = None,
    provider: str = "ollama",
):
    """
    Belgeyi kasaya yükler ve üç iş birlikte yapılır:
      1. Künye çıkarılıp kasa referans listesine eklenir (references.json)
      2. Obsidian uyumlu kaynak notu üretilir (vault/sources/<CiteKey>.md)
      3. Not parçalara bölünüp kasanın vektör DB'sine indekslenir
    """
    pid = vector_store.resolve_project(project_id)
    project_store.ensure_project(pid)

    upload_dir = project_store.sub_path(pid, "sources")
    os.makedirs(upload_dir, exist_ok=True)
    safe_name = os.path.basename(file.filename or "upload")
    file_path = os.path.join(upload_dir, safe_name)

    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    try:
        doc = document_loader.load_file(file_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Belge okunamadı: {e}")

    # 1) Künye ve referans kaydı
    ref = extractor.build_reference(doc, safe_name)
    if enrich_metadata:
        ref = await extractor.enrich_with_llm(
            ref, doc.get("full_text", ""), model=model, provider=provider
        )
    saved_ref, created = reference_store.add(pid, ref)
    if not created:
        vector_store.delete_document(saved_ref["citekey"], project_id=pid)

    # 2) Kasa notu (Obsidian MD)
    note_info = vault_manager.write_note_from_document(pid, saved_ref, doc)

    # 3) Notu vektörle
    chunks = vault_manager.note_chunks(
        pid, saved_ref, rel_path=note_info["note_path"]
    )
    count = vector_store.add_documents(chunks, saved_ref["citekey"], project_id=pid)

    # The vault note is curated, but retrieval must also cover the complete
    # uploaded document, including pages beyond the note preview.
    raw_chunks = document_loader.chunk_document(doc)
    for chunk in raw_chunks:
        chunk["metadata"] = {
            **chunk.get("metadata", {}),
            "citekey": saved_ref["citekey"],
            "title": saved_ref.get("title", ""),
            "authors": saved_ref.get("authors", ""),
            "year": str(saved_ref.get("year") or ""),
            "source": "original",
        }
    raw_count = vector_store.add_documents(
        raw_chunks, f"{saved_ref['citekey']}__raw", project_id=pid
    )
    index_manifest = vector_store.mark_indexed(pid)

    # 4) Kasa indeksini güncelle
    vault_manager.rebuild_index(pid)

    return {
        "status": "success",
        "project_id": pid,
        "filename": safe_name,
        "doc_id": saved_ref["citekey"],
        "citekey": saved_ref["citekey"],
        "reference_created": created,
        "reference": saved_ref,
        "note_path": note_info["note_path"],
        "chunks_added": count + raw_count,
        "note_chunks_added": count,
        "original_chunks_added": raw_count,
        "index_manifest": index_manifest,
        "ocr_pages": doc.get("ocr_pages", []),
        "ocr_error": doc.get("ocr_error", ""),
        "metadata": saved_ref,
        "vault_stats": vault_manager.get_stats(pid),
    }


@router.post("/api/instructions/extract")
async def extract_instructions(file: UploadFile = File(...)):
    """Markdown veya DOCX talimat dosyasını düz metne çevirir."""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".md", ".markdown", ".txt", ".docx"):
        raise HTTPException(
            status_code=400,
            detail="Yalnızca .txt, .md veya .docx dosyaları desteklenir",
        )

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(await file.read())
            temp_path = temp_file.name
        document = document_loader.load_file(temp_path)
        return {"filename": file.filename, "text": document.get("full_text", "")}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Talimat dosyası okunamadı: {exc}")
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


@router.get("/api/documents/stats")
async def document_stats(project_id: Optional[str] = None):
    """Kasanın vektör istatistikleri."""
    return vector_store.get_stats(project_id)


@router.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str, project_id: Optional[str] = None):
    """Belgeyi vektör DB ve kasa notlarından siler."""
    pid = vector_store.resolve_project(project_id)
    removed = vector_store.delete_document(doc_id, project_id=pid)
    vault_manager.delete_note(pid,
                              vault_manager.source_note_rel(doc_id))
    vault_manager.rebuild_index(pid)
    return {"status": "deleted", "doc_id": doc_id, "chunks_removed": removed}


# ─── Makale Üretimi (Paralel Ajanlar) ─────────────────────────────────
async def _run_paper_generation(
    req: PaperGenerateRequest,
    pid: str,
    progress_callback=None,
    prior_sections: Optional[Dict[str, str]] = None,
    expected_sections: Optional[List[str]] = None,
) -> Dict:
    """Senkron ve kuyruklu üretim uç noktalarının ortak uygulaması."""
    meta = project_store.get_project(pid)
    research_context = {
        "research_topic": req.research_topic or meta.get("topic", ""),
        "research_objective": req.research_objective or meta.get("objective", ""),
        "additional_notes": req.additional_notes,
        "fim_model": req.fim_model,
        "project_id": pid,
        "language": meta.get("language", "tr"),
        "citation_style": meta.get("citation_style"),
        "style_profile": meta.get("style_profile"),
        "voice_sample": meta.get("voice_sample", ""),
    }

    orchestrator = Orchestrator()
    orchestrator.configure_agents(req.agent_configs, research_context)
    fresh_results = await orchestrator.run_all_parallel(progress_callback=progress_callback)
    results = {**(prior_sections or {}), **fresh_results}
    # Önceki denemede tamamlanan bölümler yalnızca birleştirme için eklenir;
    # bu Orchestrator örneği onların ajan durumlarını sahiplenmez.
    orchestrator.results = results

    # A draft's bibliography is a view of the library, never a deletion policy.
    cleanup = {"removed": [], "skipped": True, "reason": "library_preserved"}

    full_paper = orchestrator.assemble_paper(
        resolve=req.resolve_citations, include_bibliography=req.resolve_citations
    )

    target_count = len(expected_sections or req.agent_configs)
    status = "completed" if len(results) == target_count else "partial" if results else "failed"
    return {
        "status": status,
        "project_id": pid,
        "sections": results,
        "full_paper": full_paper,
        "agent_status": orchestrator.get_all_status(),
        "section_errors": orchestrator.get_errors(),
        "agent_contracts": orchestrator.get_contracts(),
        "retryable_sections": [
            section for section, error in orchestrator.get_errors().items()
            if error.get("retryable")
        ],
        "citation_style": meta.get("citation_style"),
        "reference_cleanup": cleanup,
    }


def _new_generation_run(req: PaperGenerateRequest, pid: str) -> Dict:
    """Kuyruk ve eski beklemeli yol için ortak, güvenli metadata kaydı."""
    meta = project_store.get_project(pid)
    return run_store.create(pid, {
        "status": "queued",
        "kind": "paper_generation",
        "provider_models": req.agent_configs,
        "research_topic": req.research_topic or meta.get("topic", ""),
        "research_objective": req.research_objective or meta.get("objective", ""),
    })


@router.post("/api/paper/generate")
async def generate_paper(req: PaperGenerateRequest):
    """Tüm bölümleri doğrudan üretir (eski istemciler için beklemeli yol)."""
    pid = vector_store.resolve_project(req.project_id)
    run = _new_generation_run(req, pid)
    run_store.update(pid, run["run_id"], status="running")
    progress = {}

    async def on_progress(agent_id: str, state: str):
        progress[agent_id] = state
        run_store.update(pid, run["run_id"], agent_progress=dict(progress))

    try:
        result = await _run_paper_generation(req, pid, on_progress)
    except Exception as exc:
        run_store.update(pid, run["run_id"], status="failed", error=str(exc))
        raise

    run_store.update(
        pid, run["run_id"], status=result["status"],
        completed_sections=list(result["sections"].keys()),
        finished_at=datetime.now().isoformat(timespec="seconds"),
    )
    return {**result, "run_id": run["run_id"]}


@router.post("/api/paper/runs", status_code=202)
async def enqueue_paper_generation(req: PaperGenerateRequest):
    """Makale üretimini kalıcı durum kaydıyla kuyruğa alır.

    Yanıt hemen ``run_id`` döner. İstemci sonuç ve ilerlemeyi run uç noktasından
    izler; böylece uzun yerel model çağrısı HTTP bağlantısına bağlı değildir.
    """
    pid = vector_store.resolve_project(req.project_id)
    run = _new_generation_run(req, pid)
    progress = {}
    original_sections = list(req.agent_configs)
    pending_configs = dict(req.agent_configs)
    completed_sections = {}

    async def execute() -> Dict:
        nonlocal pending_configs, completed_sections
        async def on_progress(agent_id: str, state: str):
            progress[agent_id] = state
            run_store.update(pid, run["run_id"], agent_progress=dict(progress))
        attempt_request = req.model_copy(update={"agent_configs": pending_configs})
        result = await _run_paper_generation(
            attempt_request, pid, on_progress,
            prior_sections=completed_sections, expected_sections=original_sections,
        )
        completed_sections.update(result["sections"])
        retryable = result.get("retryable_sections", [])
        pending_configs = {
            section: req.agent_configs[section]
            for section in retryable if section in req.agent_configs
        }
        return result

    await paper_run_queue.submit(pid, run["run_id"], execute)
    return {
        "status": "queued",
        "run_id": run["run_id"],
        "project_id": pid,
    }


@router.get("/api/projects/{project_id}/runs")
async def list_project_runs(project_id: str):
    """Return persistent article-generation history for a project."""
    return {"project_id": project_id, "runs": run_store.list(project_id)}


@router.get("/api/projects/{project_id}/runs/{run_id}")
async def get_project_run(project_id: str, run_id: str):
    """Bir kuyruk işinin kalıcı durumu ve bu süreçteki çıktısını döndürür."""
    run = run_store.get(project_id, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Çalıştırma bulunamadı")
    result = paper_run_queue.result(run_id)
    return {"project_id": project_id, "run": run, "result": result}


@router.post("/api/projects/{project_id}/runs/{run_id}/cancel")
async def cancel_project_run(project_id: str, run_id: str):
    """Bekleyen veya çalışan üretimi iptal eder; taslağa sonuç yazılmaz."""
    run = await paper_run_queue.cancel(project_id, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Çalıştırma bulunamadı")
    if run.get("status") not in {"queued", "running", "cancelling", "cancelled"}:
        raise HTTPException(status_code=409, detail="Tamamlanmış çalışma iptal edilemez")
    return {"status": run.get("status"), "run_id": run_id, "project_id": project_id}


@router.post("/api/paper/generate-section")
async def generate_single_section(
    section_type: str,
    model: str,
    provider: str = "ollama",
    research_topic: str = "",
    research_objective: str = "",
    project_id: Optional[str] = None,
):
    """Tek bir bölüm üretir (kasa bağlamıyla)."""
    from backend.agents.section_agents import SectionAgent

    pid = vector_store.resolve_project(project_id)
    meta = project_store.get_project(pid)

    agent = SectionAgent(
        section_type=section_type,
        model=model,
        provider=provider
    )

    query = f"{research_topic or meta.get('topic', '')} {research_objective or meta.get('objective', '')} {section_type}"
    chunks = retriever.retrieve_index_first(query, project_id=pid)

    context = {
        "research_topic": research_topic or meta.get("topic", ""),
        "research_objective": research_objective or meta.get("objective", ""),
        "context_chunks": chunks,
        "language": meta.get("language", "tr"),
        "style_profile": meta.get("style_profile"),
        "voice_sample": meta.get("voice_sample", ""),
        "citation_style": meta.get("citation_style"),
    }

    result = await agent.execute(context)

    refs = reference_store.load(pid)
    resolved = resolve_citations(result, meta.get("citation_style"), refs)

    return {
        "section": section_type,
        "text": resolved["body"],
        "raw_text": result,
        "bibliography": resolved["bibliography"],
        "unknown_citekeys": resolved["unknown_citekeys"],
        "sources_used": len(chunks),
    }


# ─── Metin Düzenleme Araçları ──────────────────────────────────────────
@router.post("/api/tools/rewrite")
async def rewrite_text(req: RewriteRequest):
    """Akademik üslup iyileştirme."""
    instruction = (req.instructions or "").strip()
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM_PROMPT},
        {"role": "user", "content": (
            f'INPUT TEXT:\n"{req.text}"\n\n'
            f'USER INSTRUCTIONS:\n{instruction or "Preserve the meaning and improve academic clarity."}\n\n'
            "REWRITTEN ACADEMIC TEXT:"
        )}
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
    instruction = (req.instructions or "").strip()
    messages = [
        {"role": "system", "content": EXPAND_SYSTEM_PROMPT},
        {"role": "user", "content": (
            f'INPUT PARAGRAPH:\n"{req.paragraph}"\n\n'
            f'USER INSTRUCTIONS:\n{instruction or "Expand with relevant explanation, transitions and academic detail."}\n\n'
            "EXPANDED ACADEMIC PARAGRAPH:"
        )}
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
    """
    Üretilen metni üç eksende değerlendirir:
      * sadakat (kaynaklara bağlılık / halüsinasyon)
      * insansı üslup (AI izi skoru)
      * atıf doğruluğu (kasadaki kaynaklarla eşleşme)
    """
    pid = vector_store.resolve_project(req.project_id)
    meta = project_store.get_project(pid)
    refs = reference_store.load(pid)

    chunks = retriever.retrieve_index_first(
        req.generated_text[:400], project_id=pid
    )

    evaluation = await quality_judge.evaluate(
        generated_text=req.generated_text,
        context_chunks=chunks,
        model=req.model,
        provider=req.provider
    )

    style_report = analyze_style(req.generated_text, meta.get("style_profile"))
    citation_report = audit_citations(
        req.generated_text, refs, meta.get("citation_style")
    )
    evidence_by_citekey = {}
    for claim in cited_claims(req.generated_text):
        claim_query = CITEKEY_TOKEN.sub("", claim["sentence"]).strip()
        for key in claim["citekeys"]:
            candidates = vector_store.search(
                claim_query, top_k=3, project_id=pid,
                where={"citekey": key},
            )
            known = evidence_by_citekey.setdefault(key, [])
            known_texts = {item.get("text", "") for item in known}
            known.extend(item for item in candidates if item.get("text", "") not in known_texts)
    citation_report["claim_support"] = audit_claim_support(
        req.generated_text, evidence_by_citekey
    )
    if req.semantic_review:
        citation_report["claim_support"]["semantic_review"] = await semantic_claim_review(
            citation_report["claim_support"], req.model or settings.OLLAMA_JUDGE_MODEL,
            req.provider,
        )

    evaluation.update({
        "project_id": pid,
        "style": style_report,
        "citations": citation_report,
        "overall_passed": bool(
            evaluation.get("passed")
            and citation_report.get("ok")
            and style_report.get("ai_trace_score", 100) <= 45
        ),
    })
    return evaluation


@router.post("/api/quality/auto-revise")
async def auto_revise(req: EvaluateRequest):
    """Sadakat eşiği altında kalan metni otomatik revize eder."""
    pid = vector_store.resolve_project(req.project_id)
    chunks = retriever.retrieve_index_first(
        req.generated_text[:400], project_id=pid
    )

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


# ─── Alıntı Formatı Dönüşümü (Deterministik) ──────────────────────────
@router.get("/api/citations/styles")
async def citation_styles():
    """Desteklenen dergi/referans stillerini listeler."""
    return {"styles": list_styles(), "default": settings.DEFAULT_CITATION_STYLE}


@router.post("/api/citations/reformat")
async def reformat_citations(req: CitationFormatRequest):
    """
    Metindeki `[[@CiteKey]]` jetonlarını seçilen dergi formatına çevirir ve
    kaynakçayı üretir. Dönüşüm LLM'siz ve deterministiktir; kaynakça yalnızca
    kasanın referans listesinden üretilir.
    """
    pid = vector_store.resolve_project(req.project_id)
    refs = reference_store.load(pid)
    meta = project_store.get_project(pid)

    # Stil verilmediyse kasanın seçili formatı kullanılır.
    target_style = req.target_format or meta.get("citation_style")

    resolved = resolve_citations(
        req.text, target_style, refs, include_all_references=False
    )

    if resolved["style"] != meta.get("citation_style"):
        project_store.update_project(pid, citation_style=resolved["style"])

    return {
        "converted_text": resolved["body"],
        "bibliography": resolved["bibliography"] if req.include_bibliography else "",
        "format": resolved["style"],
        "format_label": resolved["style_label"],
        "numbered": resolved["numbered"],
        "entries": resolved["entries"],
        "unknown_citekeys": resolved["unknown_citekeys"],
        "unused_citekeys": resolved["unused_citekeys"],
        "token_count": resolved["token_count"],
        "project_id": pid,
    }


@router.post("/api/citations/audit")
async def audit_text_citations(req: CitationFormatRequest):
    """Metni kasadaki referanslara karşı denetler (uydurma atıf kontrolü)."""
    pid = vector_store.resolve_project(req.project_id)
    meta = project_store.get_project(pid)
    refs = reference_store.load(pid)
    return audit_citations(
        req.text, refs, req.target_format or meta.get("citation_style")
    )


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


# ═══════════════════════════════════════════════════════════════════════
# KASA (PROJECT / VAULT) YÖNETİMİ
# ═══════════════════════════════════════════════════════════════════════
class ProjectCreateRequest(BaseModel):
    title: str
    topic: str = ""
    objective: str = ""
    language: str = "tr"
    citation_style: Optional[str] = None
    target_journal: str = ""
    style_profile: Optional[str] = None
    project_id: Optional[str] = None


class ProjectUpdateRequest(BaseModel):
    title: Optional[str] = None
    topic: Optional[str] = None
    objective: Optional[str] = None
    language: Optional[str] = None
    citation_style: Optional[str] = None
    target_journal: Optional[str] = None
    style_profile: Optional[str] = None
    voice_sample: Optional[str] = None
    humanize_strength: Optional[str] = None
    review_personas: Optional[str] = None


class VaultNoteRequest(BaseModel):
    path: str
    content: str


class ConceptNoteRequest(BaseModel):
    name: str
    summary: str = ""
    points: List[str] = []
    sources: List[str] = []
    user_notes: str = ""


@router.get("/api/projects")
async def list_projects():
    """Tüm makale kasalarını listeler."""
    projects = project_store.list_projects()
    return {
        "projects": projects,
        "active": vector_store.active_project(),
        "count": len(projects),
    }


@router.post("/api/projects")
async def create_project(req: ProjectCreateRequest):
    """Yeni bir makale kasası oluşturur (her makale için ayrı kasa)."""
    try:
        meta = project_store.create_project(
            title=req.title, topic=req.topic, objective=req.objective,
            language=req.language, citation_style=req.citation_style,
            target_journal=req.target_journal, style_profile=req.style_profile,
            project_id=req.project_id,
        )
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))

    vector_store.resolve_project(meta["id"])
    vault_manager.rebuild_index(meta["id"])
    return {"status": "created", "project": meta}


@router.post("/api/projects/restore")
async def restore_project_backup(
    file: UploadFile = File(...),
    project_id: Optional[str] = None,
    overwrite: bool = False,
):
    """Yüklenen manifestli ZIP yedeğini yeni veya açıkça onaylanan kasaya açar."""
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Yalnızca .zip proje yedeği yüklenebilir.")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False, dir=project_store.backups_dir()) as output:
            temporary = output.name
            while chunk := await file.read(1024 * 1024):
                output.write(chunk)
        if project_id:
            vector_store.close_project(project_id)
        restored = project_store.restore_backup(temporary, project_id, overwrite)
        vault_manager.rebuild_index(restored["id"])
        return {"status": "restored", "project": restored}
    except (ValueError, FileExistsError) as exc:
        raise HTTPException(status_code=400 if isinstance(exc, ValueError) else 409, detail=str(exc))
    finally:
        if temporary and os.path.isfile(temporary):
            os.unlink(temporary)


@router.post("/api/projects/{project_id}/backup")
async def create_project_backup(project_id: str):
    """Etkin kasanın tam, manifestli ZIP yedeğini oluşturur."""
    try:
        result = project_store.create_backup(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {
        "status": "created", "project_id": project_id, **{key: value for key, value in result.items() if key != "path"},
        "download_url": f"/api/projects/{project_id}/backups/{result['filename']}",
    }


@router.get("/api/projects/{project_id}/backups")
async def list_project_backups(project_id: str):
    return {"project_id": project_id, "backups": project_store.list_backups(project_id)}


@router.get("/api/projects/{project_id}/backups/{filename}")
async def download_project_backup(project_id: str, filename: str):
    try:
        path = project_store.backup_path(project_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path, media_type="application/zip", filename=filename)


@router.get("/api/projects/{project_id}")
async def get_project(project_id: str):
    """Kasa bilgilerini ve istatistiklerini döndürür."""
    try:
        meta = project_store.get_project(project_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    meta["stats"] = project_store.get_stats(project_id)
    meta["vault"] = vault_manager.get_stats(project_id)
    meta["vectors"] = vector_store.get_stats(project_id)
    meta["reference_count"] = len(reference_store.load(project_id))
    return meta


@router.patch("/api/projects/{project_id}")
async def update_project(project_id: str, req: ProjectUpdateRequest):
    """Kasa ayarlarını günceller (referans formatı, stil profili, ses örneği...)."""
    try:
        meta = project_store.update_project(
            project_id, **req.model_dump(exclude_none=True)
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"status": "updated", "project": meta}


@router.delete("/api/projects/{project_id}")
async def delete_project(project_id: str):
    """Kasayı tüm içeriğiyle siler."""
    try:
        removed = project_store.delete_project(project_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    vector_store.close_project(project_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Kasa bulunamadı.")
    return {"status": "deleted", "project_id": project_id}


@router.post("/api/projects/{project_id}/activate")
async def activate_project(project_id: str):
    """İstemcinin seçtiği kasayı doğrular ve bağlantı havuzunda hazırlar."""
    pid = vector_store.resolve_project(project_id)
    return {
        "status": "active",
        "project_id": pid,
        "open_projects": vector_store.open_projects(),
        "stats": vector_store.get_stats(pid),
    }


# ─── Kasa (Vault) İşlemleri ───────────────────────────────────────────
@router.get("/api/projects/{project_id}/vault/tree")
async def vault_tree(project_id: str):
    """Kasadaki MD notlarını ağaç olarak listeler (Obsidian gezgini benzeri)."""
    return {
        "tree": vault_manager.list_tree(project_id),
        "stats": vault_manager.get_stats(project_id),
    }


@router.get("/api/projects/{project_id}/vault/context-index")
async def vault_context_index(project_id: str):
    """Hafif kasa indeksi (citekey, başlık, etiket, TL;DR)."""
    return {"index": vault_manager.context_index(project_id)}


@router.get("/api/projects/{project_id}/literature-matrix")
async def literature_matrix(project_id: str, query: str = "", limit: int = 20):
    """Kasadaki kaynaklardan kanıt bağlantılı, düzenlenebilir literatür matrisi."""
    pid = vector_store.resolve_project(project_id)
    refs = reference_store.load(pid)
    return literature_matrix_agent.build_matrix(pid, refs, query=query, limit=limit)


@router.post("/api/projects/{project_id}/method-review")
async def review_method_design(project_id: str, req: MethodReviewRequest):
    """Verilen yöntem tasarımını eksik veri uydurmadan kontrol listesine çevirir."""
    pid = vector_store.resolve_project(project_id)
    project = project_store.get_project(pid)
    return {
        "project_id": pid,
        **method_design_agent.review(
            research_topic=req.research_topic or project.get("topic", ""),
            research_objective=req.research_objective or project.get("objective", ""),
            design=req.design,
            language=project.get("language", "tr"),
        ),
    }


@router.get("/api/projects/{project_id}/vault/note")
async def read_vault_note(project_id: str, path: str):
    """Kasadaki bir notu okur."""
    try:
        content = vault_manager.read_note(project_id, path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"path": path, "content": content}


@router.put("/api/projects/{project_id}/vault/note")
async def write_vault_note(project_id: str, req: VaultNoteRequest):
    """Kasadaki notu günceller (kullanıcı elle düzenleyebilir)."""
    try:
        rel = vault_manager.write_note(project_id, req.path, req.content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "saved", "path": rel}


@router.delete("/api/projects/{project_id}/vault/note")
async def delete_vault_note(project_id: str, path: str):
    """Kasadaki notu siler."""
    removed = vault_manager.delete_note(project_id, path)
    if not removed:
        raise HTTPException(status_code=404, detail="Not bulunamadı.")
    return {"status": "deleted", "path": path}


@router.delete("/api/projects/{project_id}/vault/source-note")
async def delete_vault_source_note(project_id: str, path: str):
    """Bir kaynak notunu, referansını ve vektör parçalarını birlikte siler."""
    pid = vector_store.resolve_project(project_id)
    safe_path = path.replace("\\", "/")
    if not safe_path.startswith("sources/") or not safe_path.lower().endswith(".md"):
        raise HTTPException(status_code=400, detail="Yalnızca sources altındaki notlar silinebilir.")

    try:
        from backend.projects.vault import parse_frontmatter
        content = vault_manager.read_note(pid, safe_path)
        citekey = parse_frontmatter(content).get("citekey")
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not vault_manager.delete_note(pid, safe_path):
        raise HTTPException(status_code=404, detail="Not bulunamadı.")

    reference_removed = reference_store.delete(pid, citekey) if citekey else False
    chunks_removed = vector_store.delete_document(citekey, project_id=pid) if citekey else 0
    vault_manager.rebuild_index(pid)
    return {
        "status": "deleted", "path": safe_path, "citekey": citekey,
        "reference_removed": reference_removed, "chunks_removed": chunks_removed,
    }


@router.post("/api/projects/{project_id}/vault/index")
async def rebuild_vault_index(project_id: str):
    """`00 Index.md` içindekiler notunu yeniden üretir."""
    rel = vault_manager.rebuild_index(project_id)
    return {"status": "rebuilt", "path": rel, "stats": vault_manager.get_stats(project_id)}


@router.post("/api/projects/{project_id}/vault/concept")
async def write_concept_note(project_id: str, req: ConceptNoteRequest):
    """Tema/kavram (sentez) notu ekler."""
    rel = vault_manager.write_concept_note(
        project_id, req.name, summary=req.summary,
        points=req.points, sources=req.sources, user_notes=req.user_notes,
    )
    vault_manager.rebuild_index(project_id)
    return {"status": "created", "path": rel}


@router.post("/api/projects/{project_id}/vault/reindex-vectors")
async def reindex_vault_vectors(project_id: str):
    """
    Kasayı baştan vektörler: tüm kaynak notları yeniden parçalanıp indekslenir.
    Notlar elle düzenlendikten sonra çağrılır.
    """
    pid = vector_store.resolve_project(project_id)
    refs = reference_store.load(pid)
    by_key = {r["citekey"]: r for r in refs if r.get("citekey")}

    vector_store.clear_project(pid)
    total_chunks = 0
    indexed = 0

    for note in vault_manager.read_all_source_notes(pid):
        citekey = note["frontmatter"].get("citekey") or note["name"].replace(".md", "")
        ref = by_key.get(citekey) or {
            "citekey": citekey,
            "title": note["frontmatter"].get("title", ""),
            "authors": note["frontmatter"].get("authors", []),
            "year": note["frontmatter"].get("year", ""),
            "journal": note["frontmatter"].get("journal", ""),
            "doi": note["frontmatter"].get("doi", ""),
        }
        chunks = vault_manager.note_chunks(pid, ref, rel_path=note["path"])
        total_chunks += vector_store.add_documents(chunks, citekey, project_id=pid)
        source_file = ref.get("source_file")
        source_path = project_store.sub_path(
            pid, "sources", os.path.basename(source_file or "")
        )
        if source_file and os.path.isfile(source_path):
            try:
                source_doc = document_loader.load_file(source_path)
                raw_chunks = document_loader.chunk_document(source_doc)
                for chunk in raw_chunks:
                    chunk["metadata"] = {
                        **chunk.get("metadata", {}),
                        "citekey": citekey,
                        "title": ref.get("title", ""),
                        "authors": ref.get("authors", ""),
                        "year": str(ref.get("year") or ""),
                        "source": "original",
                    }
                total_chunks += vector_store.add_documents(
                    raw_chunks, f"{citekey}__raw", project_id=pid
                )
            except Exception as exc:
                print(f"[Reindex] Özgün kaynak okunamadı ({source_file}): {exc}")
        indexed += 1

    index_manifest = vector_store.mark_indexed(pid)

    return {
        "status": "reindexed",
        "project_id": pid,
        "notes_indexed": indexed,
        "chunks": total_chunks,
        "index_manifest": index_manifest,
        "stats": vector_store.get_stats(pid),
    }


# ═══════════════════════════════════════════════════════════════════════
# KAYNAKLAR VE REFERANSLAR
# ═══════════════════════════════════════════════════════════════════════
class ReferenceRequest(BaseModel):
    citekey: Optional[str] = None
    type: str = "journal-article"
    authors: List = []
    year: str = ""
    title: str = ""
    journal: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    doi: str = ""
    url: str = ""
    publisher: str = ""


class VerifyReferencesRequest(BaseModel):
    citekeys: List[str] = []


class CrossrefApplyItem(BaseModel):
    citekey: str
    reference: Dict
    fields: List[str] = []


class CrossrefApplyRequest(BaseModel):
    updates: List[CrossrefApplyItem] = []
    confirm: bool = False
    source_file: str = ""


class ImportReferencesRequest(BaseModel):
    content: str
    format: str = "bibtex"  # bibtex | ris

class DeleteReferencesRequest(BaseModel):
    citekeys: List[str]


@router.get("/api/projects/{project_id}/sources")
async def list_sources(project_id: str):
    """Kasadaki kaynak dosyalarını listeler."""
    directory = project_store.sub_path(project_id, "sources")
    files = []
    if os.path.isdir(directory):
        for name in sorted(os.listdir(directory)):
            full = os.path.join(directory, name)
            if os.path.isfile(full):
                files.append({
                    "filename": name,
                    "size": os.path.getsize(full),
                    "modified": datetime.fromtimestamp(
                        os.path.getmtime(full)
                    ).isoformat(timespec="seconds"),
                })
    return {"sources": files, "count": len(files)}


@router.delete("/api/projects/{project_id}/sources/{filename}")
async def delete_source(project_id: str, filename: str):
    """Kaynağı dosya, not, referans ve vektör kayıtlarıyla birlikte siler."""
    pid = vector_store.resolve_project(project_id)
    safe_name = os.path.basename(filename)
    path = project_store.sub_path(pid, "sources", safe_name)

    removed_file = False
    if os.path.isfile(path):
        os.remove(path)
        removed_file = True

    removed_chunks = 0
    for ref in reference_store.list(pid):
        if ref.get("source_file") == safe_name and ref.get("citekey"):
            removed_chunks += vector_store.delete_document(ref["citekey"], project_id=pid)
            vault_manager.delete_note(pid, vault_manager.source_note_rel(ref["citekey"]))

    removed_refs = reference_store.delete_by_source(pid, safe_name)
    vault_manager.rebuild_index(pid)

    return {
        "status": "deleted",
        "filename": safe_name,
        "file_removed": removed_file,
        "references_removed": removed_refs,
        "chunks_removed": removed_chunks,
    }


@router.get("/api/projects/{project_id}/references")
async def list_references(project_id: str, style: Optional[str] = None):
    """
    Kasanın referans listesini döndürür.
    `style` verilirse her kayıt için o stile göre biçimlenmiş metin de eklenir.
    """
    refs = reference_store.list(project_id)
    if not style:
        return {"references": refs, "count": len(refs)}

    from backend.citations.styles import bibliography_entries

    entries = {e["citekey"]: e["text"] for e in bibliography_entries(style, refs)}
    enriched = [{**r, "formatted": entries.get(r.get("citekey"), "")} for r in refs]
    return {"references": enriched, "count": len(refs), "style": style}


@router.get("/api/projects/{project_id}/references/{citekey}/source")
async def open_reference_source(project_id: str, citekey: str):
    """Serve the original uploaded file for a citation record."""
    ref = reference_store.get(project_id, citekey)
    if not ref or not ref.get("source_file"):
        raise HTTPException(status_code=404, detail="Kaynak dosyası bulunamadı")
    safe_name = os.path.basename(ref["source_file"])
    path = project_store.sub_path(project_id, "sources", safe_name)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Kaynak dosyası diskte bulunamadı")
    return FileResponse(path, filename=safe_name)


@router.post("/api/projects/{project_id}/references/{citekey}/verify")
async def verify_reference(project_id: str, citekey: str):
    """DOI'yi Crossref ile karşılaştırır; yerel referansı değiştirmez."""
    reference = reference_store.get(project_id, citekey)
    if not reference:
        raise HTTPException(status_code=404, detail="Referans bulunamadı.")
    try:
        result = await crossref_client.verify(reference)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except BibliographicServiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"citekey": citekey, **result}


@router.post("/api/projects/{project_id}/references/verify-batch")
async def verify_references_batch(project_id: str, req: VerifyReferencesRequest):
    """Seçilen DOI kayıtlarını doğrular; hiçbir referansı değiştirmez."""
    citekeys = list(dict.fromkeys(key for key in req.citekeys if key))[:20]
    if not citekeys:
        raise HTTPException(status_code=400, detail="Doğrulanacak en az bir referans seçin.")
    results = []
    for citekey in citekeys:
        reference = reference_store.get(project_id, citekey)
        if not reference:
            results.append({"citekey": citekey, "status": "not_found"})
            continue
        try:
            result = await crossref_client.verify(reference)
            results.append({"citekey": citekey, **result})
        except (ValueError, BibliographicServiceUnavailable) as exc:
            results.append({"citekey": citekey, "status": "error", "error": str(exc)})
    return {
        "project_id": project_id,
        "verified": len(results),
        "mismatches": sum(item.get("status") == "mismatch" for item in results),
        "results": results,
        "update_requires_confirmation": True,
    }


@router.post("/api/projects/{project_id}/references/apply-crossref")
async def apply_crossref_updates(project_id: str, req: CrossrefApplyRequest):
    """Önceden görülen Crossref farklarını yalnızca açık onayla uygular."""
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Crossref değişiklikleri için açık onay gerekli.")
    allowed = {"type", "authors", "year", "title", "journal", "volume", "issue", "pages", "doi", "url"}
    updated, skipped = [], []
    for item in req.updates[:20]:
        if not reference_store.get(project_id, item.citekey):
            skipped.append({"citekey": item.citekey, "reason": "Referans bulunamadı."})
            continue
        fields = [field for field in item.fields if field in allowed]
        values = {field: item.reference.get(field) for field in fields if item.reference.get(field) not in (None, "", [])}
        if not values:
            skipped.append({"citekey": item.citekey, "reason": "Uygulanacak izinli alan yok."})
            continue
        reference_store.update(project_id, item.citekey, values)
        updated.append({"citekey": item.citekey, "fields": sorted(values)})
    return {"status": "applied", "updated": updated, "skipped": skipped, "confirmation": True}


@router.get("/api/bibliography/search")
async def search_bibliography(query: str, limit: int = 10):
    """Crossref'te arar; sonuçlar kasaya ancak açık ekleme isteğiyle girer."""
    try:
        results = await crossref_client.search(query, limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except BibliographicServiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"query": query.strip(), "count": len(results), "results": results}


@router.post("/api/projects/{project_id}/references")
async def add_reference(project_id: str, req: ReferenceRequest):
    """Referans ekler (mükerrer kayıt DOI/başlık ile yakalanır)."""
    ref, created = reference_store.add(project_id, req.model_dump())
    return {
        "status": "created" if created else "exists",
        "reference": ref,
        "created": created,
    }


@router.patch("/api/projects/{project_id}/references/{citekey}")
async def update_reference(project_id: str, citekey: str, req: ReferenceRequest):
    """Referans kaydını günceller."""
    updated = reference_store.update(project_id, citekey, req.model_dump())
    if not updated:
        raise HTTPException(status_code=404, detail="Referans bulunamadı.")
    return {"status": "updated", "reference": updated}


@router.delete("/api/projects/{project_id}/references/{citekey}")
async def delete_reference(project_id: str, citekey: str):
    """Referansı siler (kasada atıfsız kalmasına dikkat edin)."""
    removed = reference_store.delete(project_id, citekey)
    if not removed:
        raise HTTPException(status_code=404, detail="Referans bulunamadı.")
    return {"status": "deleted", "citekey": citekey}


@router.post("/api/projects/{project_id}/references/delete-many")
async def delete_references(project_id: str, req: DeleteReferencesRequest):
    """Birden fazla referansı ve ilişkili kasa notlarını birlikte siler."""
    pid = vector_store.resolve_project(project_id)
    refs = reference_store.get_many(pid, req.citekeys)
    removed = reference_store.delete_many(pid, req.citekeys)
    chunks_removed = 0
    notes_removed = 0
    for ref in refs:
        citekey = ref.get("citekey")
        if not citekey:
            continue
        chunks_removed += vector_store.delete_document(citekey, project_id=pid)
        if vault_manager.delete_note(pid, vault_manager.source_note_rel(citekey)):
            notes_removed += 1
    if notes_removed:
        vault_manager.rebuild_index(pid)
    return {
        "status": "deleted", "citekeys": removed,
        "references_removed": len(removed), "notes_removed": notes_removed,
        "chunks_removed": chunks_removed,
    }


@router.post("/api/projects/{project_id}/references/import")
async def import_references(project_id: str, req: ImportReferencesRequest):
    """BibTeX veya RIS metninden toplu referans içe aktarır."""
    fmt = (req.format or "bibtex").lower()
    if fmt == "ris":
        result = reference_store.import_ris(project_id, req.content)
    else:
        result = reference_store.import_bibtex(project_id, req.content)

    return {
        "status": "imported",
        "created": len(result["created"]),
        "skipped": len(result["skipped"]),
        "references": result["created"],
        "duplicates": result["skipped"],
    }


@router.get("/api/projects/{project_id}/references/export")
async def export_references(project_id: str):
    """Kasanın referanslarını BibTeX olarak döndürür."""
    return {
        "format": "bibtex",
        "content": reference_store.export_bibtex(project_id),
    }


@router.get("/api/projects/{project_id}/bibliography")
async def project_bibliography(project_id: str, style: Optional[str] = None):
    """Kasanın kaynakçasını seçilen stilde üretir."""
    from backend.citations.styles import bibliography_entries, get_style

    meta = project_store.get_project(project_id)
    style_key = style or meta.get("citation_style")
    refs = reference_store.load(project_id)

    key, cfg = get_style(style_key)
    entries = bibliography_entries(key, refs)
    return {
        "style": key,
        "style_label": cfg["label"],
        "entries": entries,
        "count": len(entries),
        "text": "\n".join(e["text"] for e in entries),
    }


# ═══════════════════════════════════════════════════════════════════════
# İNSANSI YAZIM STİLİ
# ═══════════════════════════════════════════════════════════════════════
class StyleAnalyzeRequest(BaseModel):
    text: str
    profile: Optional[str] = None
    project_id: Optional[str] = None


class HumanizeRequest(BaseModel):
    text: str
    profile: Optional[str] = None
    strength: Optional[str] = None
    voice_sample: str = ""
    project_id: Optional[str] = None
    model: Optional[str] = None
    provider: str = "ollama"
    use_model: bool = True
    extra_instructions: str = ""


@router.get("/api/style/profiles")
async def style_profiles():
    """İnsansı yazım profillerini listeler."""
    return {"profiles": list_profiles(), "default": settings.DEFAULT_STYLE_PROFILE}


@router.post("/api/style/analyze")
async def style_analyze(req: StyleAnalyzeRequest):
    """
    Metnin AI izi skorunu ve stil metriklerini hesaplar.
    Skor düşükse metin insan yazımına daha yakındır.
    """
    profile = req.profile
    if not profile and req.project_id:
        try:
            profile = project_store.get_project(req.project_id).get("style_profile")
        except Exception:
            profile = None
    return analyze_style(req.text, profile)


@router.post("/api/style/humanize")
async def style_humanize(req: HumanizeRequest):
    """
    Metni insansı hale getirir: klişeleri temizler, cümle ritmini çeşitlendirir,
    yazarın kendi ses örneğine yaklaştırır. Atıf jetonları korunur.
    """
    profile = req.profile
    strength = req.strength
    voice_sample = req.voice_sample

    if req.project_id:
        try:
            meta = project_store.get_project(req.project_id)
            profile = profile or meta.get("style_profile")
            strength = strength or meta.get("humanize_strength")
            voice_sample = voice_sample or meta.get("voice_sample", "")
        except Exception:
            pass

    return await humanize(
        text=req.text,
        profile_key=profile,
        strength=strength,
        voice_sample=voice_sample,
        model=req.model,
        provider=req.provider,
        use_model=req.use_model,
        extra_instructions=req.extra_instructions,
    )


# ═══════════════════════════════════════════════════════════════════════
# HAKEMLİK (PEER REVIEW) VE DÜZELTME DÖNGÜSÜ
# ═══════════════════════════════════════════════════════════════════════
class ReviewPanelRequest(BaseModel):
    draft: str
    personas: Optional[List[str]] = None
    focus: str = ""
    round_number: int = 1
    project_id: Optional[str] = None
    model: Optional[str] = None
    provider: str = "ollama"
    save: bool = True


class ReviewApplyRequest(BaseModel):
    draft: str
    items: List[Dict] = []
    item_ids: Optional[List[str]] = None
    report_label: Optional[str] = None
    project_id: Optional[str] = None
    auto: bool = False          # True: ölç-düzelt-doğrula döngüsü; False: elle uygulama
    run_humanize: bool = True
    model: Optional[str] = None
    provider: str = "ollama"
    use_model: bool = True
    round_number: int = 1
    preview_id: Optional[str] = None


class ReviewPreviewRequest(BaseModel):
    draft: str
    items: List[Dict] = []
    item_ids: Optional[List[str]] = None
    report_label: Optional[str] = None
    project_id: Optional[str] = None
    run_humanize: bool = True
    model: Optional[str] = None
    provider: str = "ollama"
    use_model: bool = True
    round_number: int = 1


class RecheckRequest(BaseModel):
    draft: str
    project_id: Optional[str] = None


@router.get("/api/review/personas")
async def review_personas():
    """Hakem panelinde kullanılabilecek personaları listeler."""
    return {
        "personas": list_personas(),
        "default": settings.DEFAULT_REVIEW_PERSONAS.split(","),
    }


@router.post("/api/projects/{project_id}/review/panel")
async def run_review_panel(project_id: str, req: ReviewPanelRequest):
    """
    Seçilen hakem personalarını paralel çalıştırır ve birleşik bir rapor üretir.
    Deterministik bulgular (stil + atıf) her zaman rapora eklenir.
    """
    pid = vector_store.resolve_project(project_id)
    meta = project_store.get_project(pid)
    refs = reference_store.load(pid)

    report = await run_panel(
        draft=req.draft,
        refs=refs,
        style_key=meta.get("citation_style"),
        personas=req.personas or (meta.get("review_personas") or "").split(","),
        model=req.model,
        provider=req.provider,
        target_journal=meta.get("target_journal", ""),
        language=meta.get("language", "tr"),
        focus=req.focus,
        round_number=req.round_number,
        style_profile=meta.get("style_profile"),
    )
    report["role_contract"] = reviewer_contract(req.draft, report.get("items", []))

    label = None
    if req.save:
        label = save_report(pid, report, f"round{req.round_number}")

    return {
        "project_id": pid,
        "report_label": label,
        "report": report,
    }


@router.get("/api/projects/{project_id}/review/reports")
async def list_review_reports(project_id: str):
    """Kaydedilmiş hakem raporlarını listeler."""
    directory = project_store.sub_path(project_id, "reviews")
    reports = []
    if os.path.isdir(directory):
        for name in sorted(os.listdir(directory), reverse=True):
            if name.endswith("_report.json"):
                full = os.path.join(directory, name)
                reports.append({
                    "label": name.replace("_report.json", ""),
                    "filename": name,
                    "size": os.path.getsize(full),
                    "modified": datetime.fromtimestamp(
                        os.path.getmtime(full)
                    ).isoformat(timespec="seconds"),
                })
    return {"reports": reports, "count": len(reports)}


@router.get("/api/projects/{project_id}/review/report")
async def get_review_report(project_id: str, label: str):
    """Belirli bir hakem raporunu okur."""
    report = load_report(project_id, label)
    if not report:
        raise HTTPException(status_code=404, detail="Rapor bulunamadı.")
    return report


@router.post("/api/projects/{project_id}/review/preview")
async def review_preview(project_id: str, req: ReviewPreviewRequest):
    """Seçili hakem maddelerinin metne etkisini taslağı yazmadan gösterir."""
    pid = vector_store.resolve_project(project_id)
    meta = project_store.get_project(pid)
    refs = reference_store.load(pid)
    items = list(req.items or [])
    if not items and req.report_label:
        stored = load_report(pid, req.report_label) or {}
        items = stored.get("items", [])
    if req.item_ids:
        wanted = set(req.item_ids)
        items = [item for item in items if item.get("id") in wanted]
    items = [item for item in items if item.get("status", "open") == "open"]
    if not items:
        raise HTTPException(status_code=400, detail="Önizlenecek madde bulunamadı.")

    applied = await apply_items(
        text=req.draft, items=items, model=req.model, provider=req.provider,
        style_profile=meta.get("style_profile"), style_key=meta.get("citation_style"),
        refs=refs, humanize_strength=meta.get("humanize_strength"),
        use_model=req.use_model, language=meta.get("language", "tr"),
        run_humanize=req.run_humanize,
    )
    candidate = applied["text"]
    preview = review_preview_store.create(pid, req.draft, candidate, {**applied, "items": items})
    diff = "\n".join(difflib.unified_diff(
        (req.draft or "").splitlines(), candidate.splitlines(),
        fromfile="mevcut taslak", tofile="önerilen revizyon", lineterm="", n=2,
    ))
    return {
        "project_id": pid,
        "preview_id": preview["preview_id"],
        "changed": candidate.strip() != (req.draft or "").strip(),
        "text": candidate,
        "diff": diff,
        "applied": applied["applied"],
        "skipped": applied["skipped"],
        "warnings": applied["warnings"],
        "expires_with_base_draft": True,
    }


@router.post("/api/projects/{project_id}/review/apply")
async def review_apply(project_id: str, req: ReviewApplyRequest):
    """
    Hakem maddelerini metne uygular.

    * auto=False (elle): yalnızca seçilen maddeler uygulanır.
    * auto=True: madde listesi otomatik uygulanır, ardından stil/atıf ölçümü
      yeniden yapılır; iyileşme yoksa metin geri alınır.

    Her iki modda da sürüm ve fark dosyası kasaya kaydedilir.
    """
    pid = vector_store.resolve_project(project_id)
    meta = project_store.get_project(pid)
    refs = reference_store.load(pid)

    items = list(req.items or [])
    if not items and req.report_label:
        stored = load_report(pid, req.report_label) or {}
        items = stored.get("items", [])

    if req.item_ids:
        wanted = set(req.item_ids)
        items = [i for i in items if i.get("id") in wanted]

    items = [i for i in items if i.get("status", "open") == "open"]

    if not items:
        raise HTTPException(status_code=400, detail="Uygulanacak madde bulunamadı.")

    common = dict(
        project_id=pid, text=req.draft, items=items, refs=refs,
        style_key=meta.get("citation_style"),
        style_profile=meta.get("style_profile"),
        humanize_strength=meta.get("humanize_strength"),
        model=req.model, provider=req.provider, use_model=req.use_model,
        language=meta.get("language", "tr"), round_number=req.round_number,
    )

    if req.auto and req.preview_id:
        raise HTTPException(status_code=400, detail="Önizleme kabulü yalnızca elle düzeltme için kullanılabilir.")

    if req.auto:
        result = await revision_round(run_humanize=req.run_humanize, **common)
        return {
            "mode": "auto",
            "project_id": pid,
            "text": result["text"],
            "changed": result["changed"],
            "rolled_back": result["rolled_back"],
            "applied": result["applied"],
            "skipped": result["skipped"],
            "warnings": result["warnings"],
            "improvement": result["improvement"],
            "passed": result["passed"],
            "diff_path": result["diff_path"],
            "before": {
                "ai_trace_score": result["before"]["style"]["ai_trace_score"],
                "citation_score": result["before"]["citations"]["score"],
            },
            "after": {
                "ai_trace_score": result["after"]["style"]["ai_trace_score"],
                "citation_score": result["after"]["citations"]["score"],
                "style_ok": result["after"]["style_ok"],
                "citations_ok": result["after"]["citations_ok"],
            },
        }

    if req.preview_id:
        preview = review_preview_store.get_pending(pid, req.preview_id, req.draft)
        if not preview:
            raise HTTPException(
                status_code=409,
                detail="Önizleme geçersiz veya taslak değişmiş. Önizlemeyi yeniden oluşturun.",
            )
        applied = {
            "text": preview["candidate"],
            "applied": preview.get("applied", []),
            "skipped": preview.get("skipped", []),
            "warnings": preview.get("warnings", []),
        }
    else:
        applied = await apply_items(
            text=req.draft, items=items, model=req.model, provider=req.provider,
            style_profile=meta.get("style_profile"), style_key=meta.get("citation_style"),
            refs=refs, humanize_strength=meta.get("humanize_strength"),
            use_model=req.use_model, language=meta.get("language", "tr"),
            run_humanize=req.run_humanize,
        )

    new_text = applied["text"]
    changed = new_text.strip() != (req.draft or "").strip()
    diff_path = None
    version_path = None

    if changed:
        save_draft(pid, new_text)
        version_path = save_version(pid, new_text, f"manuel-r{req.round_number}")
        diff_path = revision_engine.write_diff(
            pid, req.draft, new_text, f"manuel-r{req.round_number}"
        )
    if req.preview_id:
        review_preview_store.mark_applied(pid, req.preview_id)

    metrics = recheck(new_text, refs, meta.get("citation_style"),
                      meta.get("style_profile"), req.round_number)

    return {
        "mode": "manual",
        "project_id": pid,
        "text": new_text,
        "changed": changed,
        "applied": applied["applied"],
        "skipped": applied["skipped"],
        "warnings": applied["warnings"],
        "diff_path": diff_path,
        "version_path": version_path,
        "after": {
            "ai_trace_score": metrics["style"]["ai_trace_score"],
            "citation_score": metrics["citations"]["score"],
            "style_ok": metrics["style_ok"],
            "citations_ok": metrics["citations_ok"],
            "passed": metrics["passed"],
        },
    }


@router.post("/api/projects/{project_id}/review/recheck")
async def review_recheck(project_id: str, req: RecheckRequest):
    """Metni stil ve atıf açısından yeniden değerlendirir (yeni tur ölçümü)."""
    pid = vector_store.resolve_project(project_id)
    meta = project_store.get_project(pid)
    refs = reference_store.load(pid)
    return recheck(
        req.draft, refs, meta.get("citation_style"),
        meta.get("style_profile"), 1,
    )


# ═══════════════════════════════════════════════════════════════════════
# TASLAK, SÜRÜMLER VE DIŞA AKTARMA
# ═══════════════════════════════════════════════════════════════════════
class DraftRequest(BaseModel):
    content: str
    save_version_file: bool = False
    label: str = "manuel"


class DraftBlockRequest(BaseModel):
    content: str


class DraftBlockMoveRequest(BaseModel):
    direction: str


class ExportRequest(BaseModel):
    format: str = "md"          # md | docx | tex | bib | json
    draft: Optional[str] = None
    style: Optional[str] = None
    title: Optional[str] = None


@router.get("/api/projects/{project_id}/draft")
async def get_draft(project_id: str):
    """Kasadaki kayıtlı taslağı okur."""
    content = read_draft(project_id)
    return {
        "project_id": project_id,
        "content": content,
        "characters": len(content),
        "document": document_model_store.get_or_build(project_id, content),
    }


@router.post("/api/projects/{project_id}/draft")
async def save_project_draft(project_id: str, req: DraftRequest):
    """Taslağı kaydeder (isteğe bağlı olarak sürüm kopyası da alır)."""
    rel = save_draft(project_id, req.content)
    version = None
    if req.save_version_file:
        version = save_version(project_id, req.content, req.label)
    return {
        "status": "saved", "path": rel, "version": version,
        "document": document_model_store.get_or_build(project_id, req.content),
    }


@router.get("/api/projects/{project_id}/draft/document")
async def get_draft_document(project_id: str):
    """Markdown taslağın blok kimlikli yan kaydını döndürür."""
    content = read_draft(project_id)
    return {"project_id": project_id, "document": document_model_store.get_or_build(project_id, content)}


@router.patch("/api/projects/{project_id}/draft/blocks/{block_id}")
async def replace_draft_block(project_id: str, block_id: str, req: DraftBlockRequest):
    """Tek bir kimlikli Markdown bloğunu değiştirir; tam taslağı yeniden yazmaz."""
    current = read_draft(project_id)
    try:
        replacement = document_model_store.replace_block(project_id, current, block_id, req.content)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Belge bloğu bulunamadı.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rel = save_draft(project_id, replacement["content"])
    document = document_model_store.get_or_build(project_id, replacement["content"])
    block = next(item for item in document["blocks"] if item["id"] == block_id)
    return {"status": "saved", "path": rel, "content": replacement["content"], "block": block, "document": document}


@router.delete("/api/projects/{project_id}/draft/blocks/{block_id}")
async def delete_draft_block(project_id: str, block_id: str):
    """Seçili blok kimliğiyle silinir; diğer bloklar yerinde korunur."""
    current = read_draft(project_id)
    try:
        change = document_model_store.remove_block(project_id, current, block_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Belge bloğu bulunamadı.") from exc
    rel = save_draft(project_id, change["content"])
    document = document_model_store.get_or_build(project_id, change["content"])
    return {"status": "saved", "path": rel, "content": change["content"], "removed": change["block"], "document": document}


@router.post("/api/projects/{project_id}/draft/blocks/{block_id}/move")
async def move_draft_block(project_id: str, block_id: str, req: DraftBlockMoveRequest):
    """Seçili bloğu yalnızca üst/alt komşusuyla yer değiştirir."""
    current = read_draft(project_id)
    try:
        change = document_model_store.move_block(project_id, current, block_id, req.direction)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Belge bloğu bulunamadı.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rel = save_draft(project_id, change["content"])
    document = document_model_store.get_or_build(project_id, change["content"])
    block = next(item for item in document["blocks"] if item["id"] == block_id)
    return {"status": "saved", "path": rel, "content": change["content"], "block": block, "document": document}


@router.get("/api/projects/{project_id}/versions")
async def project_versions(project_id: str):
    """Metin sürümlerini listeler."""
    return {"versions": list_versions(project_id)}


@router.get("/api/projects/{project_id}/versions/{name}")
async def project_version_content(project_id: str, name: str):
    """Belirli bir sürümün içeriğini okur."""
    try:
        content = read_version(project_id, name)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"name": name, "content": content}


@router.post("/api/projects/{project_id}/export")
async def export_paper(project_id: str, req: ExportRequest):
    """
    Makaleyi istenen biçimde dışa aktarır (md / docx / tex / bib / json).
    Atıflar seçilen dergi formatına çevrilir, kaynakça kasadan üretilir.
    """
    draft = req.draft
    if draft is None:
        draft = read_draft(project_id)

    try:
        result = export_project(
            project_id=project_id, draft_text=draft or "", fmt=req.format,
            style_key=req.style, title=req.title,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    result.pop("path", None)
    return {"status": "exported", "project_id": project_id, **result}


@router.get("/api/projects/{project_id}/exports")
async def list_exports(project_id: str):
    """Kasadaki dışa aktarılmış dosyaları listeler."""
    directory = project_store.sub_path(project_id, "exports")
    files = []
    if os.path.isdir(directory):
        for name in sorted(os.listdir(directory)):
            full = os.path.join(directory, name)
            if os.path.isfile(full):
                files.append({
                    "filename": name,
                    "rel_path": f"exports/{name}",
                    "size": os.path.getsize(full),
                    "modified": datetime.fromtimestamp(
                        os.path.getmtime(full)
                    ).isoformat(timespec="seconds"),
                })
    return {"exports": files, "count": len(files)}


# ═══════════════════════════════════════════════════════════════════════
# SİSTEM DURUMU
# ═══════════════════════════════════════════════════════════════════════
@router.get("/api/system/status")
async def system_status():
    """
    Ollama, embedding arka ucu, açık kasalar ve kota durumunu tek çağrıda döndürür.
    Arayüz açılışında tek istek ile tüm durumu almak için kullanılır.
    """
    models = await model_manager.list_ollama_models()
    active = vector_store.active_project()

    return {
        "ollama": {
            "available": bool(models),
            "base_url": settings.OLLAMA_BASE_URL,
            "model_count": len(models),
            "models": models[:12],
        },
        "embedder": embedder_info(),
        "providers": model_manager.provider_status(),
        "vector_store": vector_store.get_stats(active),
        "memory_policy": {
            "max_open_vector_dbs": settings.MAX_OPEN_VECTOR_DBS,
            "open_projects": vector_store.open_projects(),
        },
        "projects": {
            "count": len(project_store.list_projects()),
            "active": active,
            "root": project_store.root,
        },
        "defaults": {
            "citation_style": settings.DEFAULT_CITATION_STYLE,
            "style_profile": settings.DEFAULT_STYLE_PROFILE,
            "humanize_strength": settings.DEFAULT_HUMANIZE_STRENGTH,
            "style_trace_threshold": settings.STYLE_TRACE_THRESHOLD,
            "faithfulness_threshold": settings.FAITHFULNESS_THRESHOLD,
            "max_revision_rounds": settings.MAX_REVISION_ROUNDS,
        },
    }


@router.post("/api/system/migrate-legacy")
async def migrate_legacy_store():
    """
    Eski tek havuzlu vektör veritabanını (`data/vectordb`) varsayılan kasaya
    taşır. İşlem tek seferliktir ve işaret dosyasıyla korunur.
    """
    return vector_store.migrate_legacy()


# ═══════════════════════════════════════════════════════════════════════
# SAĞLAYICI ANAHTARLARI (.env üzerinden yönetilir)
# ═══════════════════════════════════════════════════════════════════════
ENV_PATH = Path(__file__).resolve().parents[2] / ".env"

PROVIDER_ENV_MAP = {
    "openai": {
        "api_key": "OPENAI_API_KEY",
        "base_url": "OPENAI_BASE_URL",
        "model": "OPENAI_MODEL",
    },
    "openrouter": {
        "api_key": "OPENROUTER_API_KEY",
        "base_url": "OPENROUTER_BASE_URL",
        "model": "OPENROUTER_MODEL",
        "referer": "OPENROUTER_REFERER",
        "title": "OPENROUTER_TITLE",
    },
    "ollama": {
        "base_url": "OLLAMA_BASE_URL",
    },
    "lmstudio": {
        "base_url": "LMSTUDIO_BASE_URL",
        "model": "LMSTUDIO_MODEL",
    },
}


class ProviderSettingsRequest(BaseModel):
    provider: str                      # openai | openrouter | ollama | lmstudio
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    referer: Optional[str] = None
    title: Optional[str] = None
    clear_key: bool = False            # anahtarı sil


def _mask_secret(value: Optional[str]) -> str:
    """API anahtarını arayüzde güvenle göstermek için maskeler."""
    if not value:
        return ""
    if len(value) <= 10:
        return "•" * len(value)
    return f"{value[:6]}…{value[-4:]}"


def _update_env_file(updates: Dict[str, str]) -> Dict:
    """
    .env dosyasındaki anahtarları günceller; diğer satırları ve yorumları korur.
    Olmayan anahtarlar dosyanın sonuna eklenir.
    """
    updated: List[str] = []
    lines: List[str] = []

    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"
            updated.append(key)

    appended = list(remaining.keys())
    for key, value in remaining.items():
        lines.append(f"{key}={value}")

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"updated": updated, "appended": appended}


def _reload_provider_settings() -> None:
    """`.env` dosyasını yeniden okuyup çalışan süreçteki ayarlara uygular."""
    try:
        fresh = type(settings)(_env_file=str(ENV_PATH))
        for field in ("OLLAMA_BASE_URL", "LMSTUDIO_BASE_URL", "LMSTUDIO_MODEL",
                      "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL",
                      "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL",
                      "OPENROUTER_MODEL", "OPENROUTER_REFERER", "OPENROUTER_TITLE"):
            setattr(settings, field, getattr(fresh, field))

        model_manager.ollama_url = settings.OLLAMA_BASE_URL
        model_manager.lmstudio_url = settings.LMSTUDIO_BASE_URL
        model_manager.lmstudio_model = settings.LMSTUDIO_MODEL
        model_manager.openai_key = settings.OPENAI_API_KEY
        model_manager.openai_url = settings.OPENAI_BASE_URL
        model_manager.openrouter_key = settings.OPENROUTER_API_KEY
        model_manager.openrouter_url = settings.OPENROUTER_BASE_URL
        model_manager.openrouter_referer = settings.OPENROUTER_REFERER
        model_manager.openrouter_title = settings.OPENROUTER_TITLE
    except Exception as e:
        print(f"[Settings] .env yeniden yüklenemedi: {e}")


@router.get("/api/settings/providers")
async def get_provider_settings():
    """
    Sağlayıcı anahtar/URL/model ayarlarını (anahtar maskeli) döndürür.
    Arayüzdeki "API Anahtarları" penceresi bu veriyi kullanır.
    """
    return {
        "env_path": str(ENV_PATH),
        "providers": {
            "ollama": {
                "label": "Ollama (Yerel)",
                "requires_key": False,
                "configured": True,
                "base_url": settings.OLLAMA_BASE_URL,
                "model": settings.OLLAMA_RAG_MODEL,
                "api_key_masked": "",
            },
            "lmstudio": {
                "label": "LM Studio (Yerel)",
                "requires_key": False,
                "configured": bool(settings.LMSTUDIO_BASE_URL),
                "base_url": settings.LMSTUDIO_BASE_URL,
                "model": settings.LMSTUDIO_MODEL,
                "api_key_masked": "",
            },
            "openai": {
                "label": "OpenAI API",
                "requires_key": True,
                "configured": bool(settings.OPENAI_API_KEY),
                "api_key_masked": _mask_secret(settings.OPENAI_API_KEY),
                "base_url": settings.OPENAI_BASE_URL,
                "model": settings.OPENAI_MODEL,
                "env_key": "OPENAI_API_KEY",
            },
            "openrouter": {
                "label": "OpenRouter",
                "requires_key": True,
                "configured": bool(settings.OPENROUTER_API_KEY),
                "api_key_masked": _mask_secret(settings.OPENROUTER_API_KEY),
                "base_url": settings.OPENROUTER_BASE_URL,
                "model": settings.OPENROUTER_MODEL,
                "referer": settings.OPENROUTER_REFERER,
                "title": settings.OPENROUTER_TITLE,
                "env_key": "OPENROUTER_API_KEY",
            },
        },
    }


@router.post("/api/settings/providers")
async def update_provider_settings(req: ProviderSettingsRequest):
    """
    Sağlayıcı API anahtarını / URL'sini / varsayılan modelini `.env` dosyasına
    yazar ve çalışan sürece **anında** uygular (sunucuyu yeniden başlatmaya gerek
    yoktur).

    Anahtarlar yalnızca yerel makinede, `.gitignore`'da olan `.env` dosyasında
    saklanır. Boş bırakılan alanlar mevcut değeri korur.
    """
    provider = (req.provider or "").strip().lower()
    if provider not in PROVIDER_ENV_MAP:
        raise HTTPException(status_code=400, detail=f"Desteklenmeyen sağlayıcı: {provider}")

    mapping = PROVIDER_ENV_MAP[provider]
    updates: Dict[str, str] = {}

    api_key_field = mapping.get("api_key")
    if api_key_field:
        if req.clear_key:
            updates[api_key_field] = ""
        elif req.api_key and req.api_key.strip():
            updates[api_key_field] = req.api_key.strip()

    for field_name, env_name in (
        ("base_url", "base_url"),
        ("model", "model"),
        ("referer", "referer"),
        ("title", "title"),
    ):
        env_key = mapping.get(env_name)
        value = getattr(req, field_name, None)
        if env_key and value and value.strip():
            updates[env_key] = value.strip()

    if not updates:
        raise HTTPException(status_code=400, detail="Güncellenecek alan gönderilmedi.")

    write_result = _update_env_file(updates)
    _reload_provider_settings()

    # Yeni anahtarla model listesini tazele
    if provider == "openai":
        models = await model_manager.list_openai_models()
    elif provider == "openrouter":
        models = await model_manager.list_openrouter_models()
    elif provider == "lmstudio":
        models = await model_manager.list_lmstudio_models()
    else:
        models = await model_manager.list_ollama_models()

    return {
        "status": "saved",
        "provider": provider,
        "written": write_result,
        "env_path": str(ENV_PATH),
        "configured": bool(
            model_manager.openrouter_key if provider == "openrouter"
            else (model_manager.openai_key if provider == "openai" else True)
        ),
        "models": models,
        "model_count": len(models),
        "providers": model_manager.provider_status(),
    }


@router.delete("/api/settings/providers/{provider}")
async def delete_provider_key(provider: str):
    """Bir sağlayıcının API anahtarını `.env`'den temizler."""
    provider = (provider or "").strip().lower()
    mapping = PROVIDER_ENV_MAP.get(provider) or {}
    api_key_field = mapping.get("api_key")
    if not api_key_field:
        raise HTTPException(status_code=400, detail="Bu sağlayıcı için anahtar yok.")

    _update_env_file({api_key_field: ""})
    _reload_provider_settings()
    return {
        "status": "cleared",
        "provider": provider,
        "providers": model_manager.provider_status(),
    }
