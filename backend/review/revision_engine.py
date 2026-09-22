"""
Revizyon Motoru - Hakem maddelerini metne uygular ve döngüyü yönetir.

İki kullanım biçimi vardır:
  * Elle: kullanıcı rapordaki maddelerden istediklerini seçer, sistem yalnızca
    o maddeleri uygular (ilgili pasajı hedefli olarak yeniden yazar).
  * Otomatik: seçilen maddeler sırayla uygulanır, ardından stil analizi ve
    atıf denetimi yeniden çalıştırılır; iyileşme yoksa sürüm geri alınır.

Atıf jetonları `[[@CiteKey]]` her aşamada korunur; kaynakça dönüşümü yine
deterministik katmanda yapılır.
"""
import difflib
import os
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backend.citations.audit import audit_citations
from backend.projects.project_store import project_store
from backend.style.detector import analyze_style
from backend.style.humanizer import humanize, protect_citations, restore_citations

QUOTE_MIN_LEN = 12


def find_quote_span(text: str, quote: str) -> Optional[Tuple[int, int]]:
    """
    Hakem maddesindeki alıntıyı metinde bulur ve karakter aralığını döndürür.
    Tam eşleşme yoksa boşluk/noktalama toleranslı arama yapar.
    """
    text = text or ""
    quote = (quote or "").strip().strip('"').strip("“”")
    if len(quote) < QUOTE_MIN_LEN:
        return None

    idx = text.find(quote)
    if idx >= 0:
        return idx, idx + len(quote)

    normalized = re.sub(r"\s+", " ", quote)
    pattern = re.escape(normalized).replace(r"\ ", r"\s+")
    match = re.search(pattern, text, re.I)
    if match:
        return match.start(), match.end()

    words = [w for w in re.findall(r"\w+", normalized) if len(w) > 2][:10]
    if len(words) >= 5:
        pattern = r"\s+".join(re.escape(w) for w in words)
        match = re.search(pattern, text, re.I)
        if match:
            return match.start(), match.end()
    return None


async def rewrite_region(
    text: str,
    start: int,
    end: int,
    instruction: str,
    model: Optional[str] = None,
    provider: str = "ollama",
    style_profile: Optional[str] = None,
    language: str = "tr",
) -> str:
    """
    Metnin yalnızca [start, end) aralığını, verilen talimata göre yeniden yazar.
    Çevre metne dokunulmaz; atıf jetonları korunur.
    """
    from config import settings
    from backend.models.model_manager import model_manager
    from backend.style.profiles import get_profile

    before, selected, after = text[:start], text[start:end], text[end:]
    profile = get_profile(style_profile or settings.DEFAULT_STYLE_PROFILE)
    model = model or settings.OLLAMA_RAG_MODEL

    masked_selected, tokens = protect_citations(selected)
    masked_before, _ = protect_citations(before)
    masked_after, _ = protect_citations(after)

    messages = [
        {"role": "system", "content": (
            "You are a precise academic text editor. You rewrite ONLY the SELECTED REGION.\n"
            "RULES:\n"
            "- Keep every citation placeholder token (\\u0001CKn\\u0001) exactly as-is, in place.\n"
            "- Preserve all numbers, units, chemical formulas and technical terms.\n"
            f"- Keep the language of the manuscript ({language}).\n"
            "- Do not add new information or citations. Do not repeat the surrounding text.\n"
            "- Output ONLY the replacement text for the selected region.\n\n"
            f"STYLE PROFILE: {profile['prompt']}"
        )},
        {"role": "user", "content": (
            f"SURROUNDING CONTEXT (do not modify):\n...{masked_before[-200:]}"
            f"[SELECTED REGION START]{masked_selected}[SELECTED REGION END]{masked_after[:200]}...\n\n"
            f"EDIT INSTRUCTION: {instruction}\n\n"
            f"SELECTED REGION:\n{masked_selected}\n\nREPLACEMENT TEXT:"
        )},
    ]

    raw = await model_manager.generate(
        provider=provider, model=model, messages=messages,
        temperature=0.5, max_tokens=min(2048, max(256, len(selected) * 3)), stream=False,
    )
    replacement = restore_citations((raw or "").strip(), tokens)

    if not replacement or len(replacement) < 20:
        return text
    if len(tokens) and len(protect_citations(replacement)[1]) < len(tokens):
        return text
    if len(replacement) > max(400, len(selected) * 4):
        return text

    return before + replacement + after


async def apply_items(
    text: str,
    items: List[Dict],
    model: Optional[str] = None,
    provider: str = "ollama",
    style_profile: Optional[str] = None,
    style_key: str = "ieee",
    refs: Optional[List[Dict]] = None,
    humanize_strength: str = "balanced",
    use_model: bool = True,
    language: str = "tr",
    run_humanize: bool = True,
) -> Dict:
    """
    Verilen hakem maddelerini metne uygular.

    Alıntısı metinde bulunabilen maddeler hedefli (bölgesel) yeniden yazılır;
    dil/üslup maddeleri ve hedeflenemeyen maddeler tek bir insansılaştırma
    geçişinde toplu olarak ele alınır.
    """
    result = text or ""
    applied: List[Dict] = []
    skipped: List[Dict] = []
    warnings: List[str] = []
    global_instructions: List[str] = []
    language_instructions: List[str] = []

    for item in items or []:
        item_id = item.get("id") or f"{item.get('persona', 'item')}-?"
        instruction = " ".join(
            part for part in (item.get("comment"), item.get("suggestion")) if part
        ).strip()
        if not instruction:
            skipped.append({"id": item_id, "reason": "Madde metni boş."})
            continue

        if item.get("persona") == "language":
            language_instructions.append(instruction)
            continue

        if not use_model:
            skipped.append({"id": item_id, "reason": "Model kapalı; hedefli yeniden yazım yapılamadı."})
            continue

        span = find_quote_span(result, item.get("quote", ""))
        if not span:
            global_instructions.append(instruction)
            continue

        new_text = await rewrite_region(
            result, span[0], span[1], instruction,
            model=model, provider=provider, style_profile=style_profile, language=language,
        )
        if new_text != result:
            result = new_text
            applied.append({
                "id": item_id, "method": "region-rewrite",
                "target": (item.get("quote") or "")[:100],
            })
        else:
            skipped.append({"id": item_id, "reason": "Bölge yeniden yazılamadı; metin değişmedi."})

    pending = language_instructions + global_instructions
    if run_humanize and pending:
        human = await humanize(
            result, profile_key=style_profile, strength=humanize_strength,
            model=model, provider=provider, use_model=use_model,
            extra_instructions="\n".join(f"- {p}" for p in pending),
        )
        if human.get("changed"):
            result = human["text"]
            applied.append({
                "id": "language-pass", "method": "humanize",
                "score_gain": human.get("score_gain"),
                "items": len(pending),
            })
        warnings.extend(human.get("warnings") or [])

    return {
        "text": result,
        "applied": applied,
        "skipped": skipped,
        "warnings": warnings,
        "instructions_used": pending,
    }


# ─── Sürüm ve Fark Yönetimi ───────────────────────────────────────────
def save_draft(project_id: str, text: str) -> str:
    """Makalenin güncel taslağını ve blok kimlikli yan kaydını kaydeder."""
    path = project_store.sub_path(project_id, "drafts", "draft.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    import tempfile
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=os.path.dirname(path), delete=False) as f:
            temporary = f.name
            f.write(text or "")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
    # Markdown kanonik kayıttır; yan kaydın üretilememesi taslağı bozmaz.
    try:
        from backend.projects.document_model import document_model_store
        document_model_store.sync(project_id, text or "")
    except Exception as exc:
        print(f"[RevisionEngine] Belge blok modeli güncellenemedi: {exc}")
    return "drafts/draft.md"


def read_draft(project_id: str) -> str:
    """Kayıtlı taslağı okur (yoksa boş metin)."""
    path = project_store.sub_path(project_id, "drafts", "draft.md")
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def save_version(project_id: str, text: str, label: Optional[str] = None) -> str:
    """Bir metin sürümünü drafts/versions/ altına kaydeder."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_label = re.sub(r"[^A-Za-z0-9_\-]", "-", label or "surum")
    rel = f"drafts/versions/{stamp}_{safe_label}.md"
    path = project_store.sub_path(project_id, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text or "")
    return rel


def list_versions(project_id: str) -> List[Dict]:
    """Kasadaki metin sürümlerini listeler (en yeni önce)."""
    directory = project_store.sub_path(project_id, "drafts", "versions")
    if not os.path.isdir(directory):
        return []
    items = []
    for name in os.listdir(directory):
        full = os.path.join(directory, name)
        if not os.path.isfile(full):
            continue
        items.append({
            "name": name,
            "path": f"drafts/versions/{name}",
            "size": os.path.getsize(full),
            "modified": datetime.fromtimestamp(os.path.getmtime(full)).isoformat(timespec="seconds"),
        })
    return sorted(items, key=lambda x: x["name"], reverse=True)


def read_version(project_id: str, name: str) -> str:
    """Belirli bir sürümü okur."""
    safe = os.path.basename(name)
    path = project_store.sub_path(project_id, "drafts", "versions", safe)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Sürüm bulunamadı: {safe}")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write_diff(project_id: str, old_text: str, new_text: str, label: str) -> str:
    """İki metin arasındaki farkı Markdown diff dosyası olarak yazar."""
    diff_lines = list(difflib.unified_diff(
        (old_text or "").splitlines(), (new_text or "").splitlines(),
        fromfile="onceki", tofile="yeni", lineterm="", n=1,
    ))
    safe_label = re.sub(r"[^A-Za-z0-9_\-]", "-", label)
    rel = f"reviews/{safe_label}_diff.md"
    path = project_store.sub_path(project_id, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# Revizyon Farkı — {safe_label}\n\n```diff\n")
        f.write("\n".join(diff_lines) if diff_lines else "(değişiklik yok)")
        f.write("\n```\n")
    return rel


# ─── Yeniden Değerlendirme ────────────────────────────────────────────
def recheck(
    text: str,
    refs: Optional[List[Dict]] = None,
    style_key: str = "ieee",
    style_profile: Optional[str] = None,
    round_number: int = 1,
) -> Dict:
    """
    Metni stil ve atıf açısından yeniden değerlendirir; geçme durumunu döndürür.
    """
    from config import settings

    analysis = analyze_style(text, style_profile or settings.DEFAULT_STYLE_PROFILE)
    audit = audit_citations(text, refs or [], style_key)

    style_ok = analysis["ai_trace_score"] <= settings.STYLE_TRACE_THRESHOLD
    citations_ok = bool(audit["ok"])

    return {
        "round": round_number,
        "style": analysis,
        "citations": audit,
        "style_ok": style_ok,
        "citations_ok": citations_ok,
        "passed": style_ok and citations_ok,
        "thresholds": {
            "ai_trace_score_max": settings.STYLE_TRACE_THRESHOLD,
        },
    }


async def revision_round(
    project_id: str,
    text: str,
    items: List[Dict],
    refs: Optional[List[Dict]] = None,
    style_key: str = "ieee",
    style_profile: Optional[str] = None,
    humanize_strength: str = "balanced",
    model: Optional[str] = None,
    provider: str = "ollama",
    use_model: bool = True,
    language: str = "tr",
    round_number: int = 1,
    run_humanize: bool = True,
    save_versions: bool = True,
) -> Dict:
    """
    Bir revizyon turunu uçtan uca yürütür:
    ölç -> uygula -> yeniden ölç -> iyileşme yoksa geri al -> sürüm/fark kaydet.
    """
    before = recheck(text, refs, style_key, style_profile, round_number)

    if save_versions:
        save_version(project_id, text, f"r{round_number}-oncesi")

    applied = await apply_items(
        text=text, items=items, model=model, provider=provider,
        style_profile=style_profile, style_key=style_key, refs=refs,
        humanize_strength=humanize_strength, use_model=use_model,
        language=language, run_humanize=run_humanize,
    )

    new_text = applied["text"]
    after = recheck(new_text, refs, style_key, style_profile, round_number)

    changed = new_text.strip() != (text or "").strip()
    improved = (
        after["style"]["ai_trace_score"] <= before["style"]["ai_trace_score"] + 0.01
        and after["citations"]["score"] >= before["citations"]["score"] - 0.01
    )

    rolled_back = False
    diff_rel = None
    if changed and not improved:
        rolled_back = True
        new_text = text
        after = before
    elif changed:
        save_draft(project_id, new_text)
        if save_versions:
            save_version(project_id, new_text, f"r{round_number}-sonrasi")
        diff_rel = write_diff(project_id, text, new_text, f"r{round_number}")

    return {
        "round": round_number,
        "text": new_text,
        "changed": changed and not rolled_back,
        "rolled_back": rolled_back,
        "applied": applied["applied"],
        "skipped": applied["skipped"],
        "warnings": applied["warnings"],
        "before": before,
        "after": after,
        "improvement": {
            "ai_trace_score": round(
                before["style"]["ai_trace_score"] - after["style"]["ai_trace_score"], 1
            ),
            "citation_score": round(
                after["citations"]["score"] - before["citations"]["score"], 1
            ),
        },
        "diff_path": diff_rel,
        "passed": after["passed"],
    }
