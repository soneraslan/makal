"""
Hakem Paneli (Peer Review) - Çoklu hakem personası ile değerlendirme.

Her persona farklı bir hakem rolünü canlandırır ve yapılandırılmış bir
rapor üretir. Raporun her maddesi tek tek uygulanabilir (elle veya
otomatik), böylece "hakem -> düzeltme -> yeniden değerlendirme" döngüsü
kurulabilir.

Model erişilemezse panel tamamen deterministik denetimlerle (stil analizi
ve atıf denetimi) çalışmaya devam eder.
"""
import asyncio
import json
import os
import re
from datetime import datetime
from typing import Dict, List, Optional

from backend.citations.audit import audit_citations
from backend.citations.styles import CITEKEY_TOKEN
from backend.review.revision_engine import find_quote_span
from backend.style.detector import analyze_style
from backend.style.humanizer import format_style_brief

# ─── Hakem Personaları ────────────────────────────────────────────────
REVIEW_PERSONAS: Dict[str, Dict] = {
    "methodology": {
        "label": "Hakem 1 - Metodoloji ve Deneysel Tasarım",
        "focus": "Deneysel tasarım, karakterizasyon yeterliliği, tekrarlanabilirlik, hata analizi",
        "checklist": [
            "Numune hazırlama ve ısıl işlem parametreleri tam ve tekrarlanabilir mi?",
            "Karakterizasyon yöntemleri (XRD, SEM/TEM/EBSD, çekme testi) iddiaları destekliyor mu?",
            "Ölçüm hatası, tekrar sayısı ve istatistiksel anlamlılık bildirilmiş mi?",
            "Sonuçlar bağımsız olarak doğrulanabilir mi?",
        ],
    },
    "domain": {
        "label": "Hakem 2 - Alan Uzmanı (Malzeme/Metalurji)",
        "focus": "Literatür konumu, özgünlük, mekanizma yorumlarının doğruluğu",
        "checklist": [
            "Çalışma alanın güncel literatürü içinde doğru konumlandırılmış mı?",
            "Öne sürülen mekanizma (karbon bölümlenmesi, TRIP, kalıntı östenit kararlılığı) kanıtlarla tutarlı mı?",
            "Özgün katkı net biçimde tanımlanmış mı?",
            "Gözden kaçan kritik referanslar var mı?",
        ],
    },
    "skeptic": {
        "label": "Hakem 3 - Şüpheci Değerlendirici",
        "focus": "Kanıt gücü, aşırı genelleme, alternatif açıklamalar",
        "checklist": [
            "Her iddia sunulan verilerle destekleniyor mu, yoksa aşırı genelleme mi var?",
            "Alternatif açıklamalar tartışılmış mı?",
            "Sınırlılıklar dürüstçe beyan edilmiş mi?",
            "Korelasyon nedensellik gibi sunulmuş mu?",
        ],
    },
    "editor": {
        "label": "Editör - Kapsam ve Yapı",
        "focus": "Dergi kapsamı, IMRaD yapısı, katkı beyanı, etik",
        "checklist": [
            "Makale hedef derginin kapsamına ve formatına uygun mu?",
            "Başlık, özet ve anahtar kelimeler içeriği doğru yansıtıyor mu?",
            "Bölümler IMRaD akışına uygun ve dengeli mi?",
            "Çıkar çatışması, veri erişilebilirliği ve etik beyanlar tam mı?",
        ],
    },
    "language": {
        "label": "Dil Editörü - Üslup ve İnsansı Anlatım",
        "focus": "Akademik ton, cümle ritmi, AI izleri, terim tutarlılığı",
        "checklist": [
            "Cümle uzunlukları çeşitli mi, yoksa tekdüze mi?",
            "Klişe/şablon ifadeler ve bağlaç enflasyonu var mı?",
            "Terimler tutarlı mı?",
            "Metin doğal insan yazımı gibi okunuyor mu?",
        ],
    },
    "citation": {
        "label": "Atıf ve Etik Denetçisi",
        "focus": "Atıf doğruluğu, kaynak-iddia eşleşmesi, eksik/kayıp atıflar",
        "checklist": [
            "Metindeki her atıf kasadaki gerçek bir kaynağa karşılık geliyor mu?",
            "Kaynakçada durup metinde atıfsız kalan kaynaklar var mı?",
            "İddialar kaynaklarla eşleşiyor mu, aktarım hatası var mı?",
            "Veri/şekil kaynakları belirtilmiş mi?",
        ],
    },
}

DEFAULT_PERSONAS = ["methodology", "domain", "skeptic", "editor", "language", "citation"]

_RECOMMENDATION_SEVERITY = {
    "accept": 0, "minor_revision": 1, "major_revision": 2, "reject": 3,
}


def list_personas() -> List[Dict]:
    """Panellerde seçilebilecek hakem listesi."""
    return [
        {"key": key, "label": cfg["label"], "focus": cfg["focus"], "checklist": cfg["checklist"]}
        for key, cfg in REVIEW_PERSONAS.items()
    ]


def build_persona_messages(
    persona_key: str,
    draft: str,
    target_journal: str = "",
    language: str = "tr",
    focus: str = "",
    style_brief: str = "",
    citation_brief: str = "",
) -> List[Dict[str, str]]:
    """Bir hakem personası için model mesajlarını kurar."""
    persona = REVIEW_PERSONAS.get(persona_key) or REVIEW_PERSONAS["skeptic"]
    checklist = "\n".join(f"- {c}" for c in persona["checklist"])

    system = (
        f"You are {persona['label']}, a demanding but fair peer reviewer for an international "
        f"academic journal{(' in ' + target_journal) if target_journal else ''}.\n"
        f"Your review focus: {persona['focus']}.\n\n"
        "REVIEW CHECKLIST:\n"
        f"{checklist}\n\n"
        "RULES:\n"
        "- Judge only what is written. Never invent problems the text does not show.\n"
        "- Every issue must quote a short VERBATIM snippet from the manuscript as evidence.\n"
        "- Be specific and actionable; the author must be able to fix it directly.\n"
        "- Output JSON ONLY, no markdown fences, no commentary.\n\n"
        "OUTPUT SCHEMA:\n"
        "{\n"
        '  "summary": "3-5 sentence overall assessment",\n'
        '  "scores": {"novelty": 1-5, "methodology": 1-5, "clarity": 1-5, "contribution": 1-5},\n'
        '  "recommendation": "accept | minor_revision | major_revision | reject",\n'
        '  "major_issues": [{"section": "section name", "quote": "verbatim snippet", '
        '"comment": "why this is a problem", "suggestion": "concrete fix"}],\n'
        '  "minor_issues": [{"section": "...", "quote": "...", "comment": "...", "suggestion": "..."}]\n'
        "}"
    )

    user = (
        f"MANUSCRIPT LANGUAGE: {language}\n"
        f"{('ADDITIONAL REVIEW FOCUS: ' + focus) if focus else ''}\n\n"
        f"OBJECTIVE STYLE ANALYSIS:\n{style_brief}\n\n"
        f"OBJECTIVE CITATION AUDIT:\n{citation_brief}\n\n"
        f"MANUSCRIPT:\n{draft}"
    )

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def parse_review_json(raw: str) -> Dict:
    """Hakem çıktısındaki JSON'u güvenli biçimde ayrıştırır."""
    text = raw or ""
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1)

    data = None
    try:
        data = json.loads(text.strip())
    except Exception:
        brace = re.search(r"\{[\s\S]*\}", text)
        if brace:
            try:
                data = json.loads(brace.group())
            except Exception:
                data = None

    if not isinstance(data, dict):
        return {}

    def _issues(key: str) -> List[Dict]:
        out: List[Dict] = []
        for item in data.get(key) or []:
            if isinstance(item, str):
                out.append({"section": "", "quote": "", "comment": item, "suggestion": ""})
            elif isinstance(item, dict):
                out.append({
                    "section": str(item.get("section") or ""),
                    "quote": str(item.get("quote") or ""),
                    "comment": str(item.get("comment") or item.get("issue") or ""),
                    "suggestion": str(item.get("suggestion") or item.get("fix") or ""),
                })
        return out

    raw_scores = data.get("scores") if isinstance(data.get("scores"), dict) else {}
    scores = {}
    for key in ("novelty", "methodology", "clarity", "contribution"):
        try:
            scores[key] = max(1, min(5, int(float(str(raw_scores.get(key, 3)).split()[0]))))
        except Exception:
            scores[key] = 3

    recommendation = str(data.get("recommendation") or "").strip().lower().replace(" ", "_")
    if recommendation not in _RECOMMENDATION_SEVERITY:
        recommendation = "minor_revision"

    return {
        "summary": str(data.get("summary") or ""),
        "scores": scores,
        "recommendation": recommendation,
        "major_issues": _issues("major_issues"),
        "minor_issues": _issues("minor_issues"),
    }


# ─── Deterministik Bulgular ───────────────────────────────────────────
def format_citation_brief(citation_audit: Dict) -> str:
    """Atıf denetimini hakeme verilecek kısa metne çevirir."""
    lines = [
        f"- Atıf denetim puanı: {citation_audit.get('score')} / 100",
        f"- Kaynak sayısı: {citation_audit.get('counts', {}).get('references')}, "
        f"metinde atfedilen: {citation_audit.get('counts', {}).get('cited')}",
    ]
    for finding in citation_audit.get("findings", []):
        lines.append(f"- [{finding['severity']}] {finding['message']} Kanıt: {finding.get('evidence', '')}")
    if not citation_audit.get("findings"):
        lines.append("- Otomatik denetimde atıf sorunu bulunmadı.")
    return "\n".join(lines)


def deterministic_items(
    style_analysis: Dict,
    citation_audit: Dict,
    round_number: int = 1,
) -> List[Dict]:
    """Model olmadan da üretilebilen, kural tabanlı hakem maddeleri."""
    items: List[Dict] = []

    for finding in citation_audit.get("findings", []):
        items.append({
            "persona": "citation",
            "severity": finding.get("severity", "minor"),
            "section": "Kaynakça / Atıflar",
            "quote": finding.get("evidence", "")[:200],
            "comment": finding.get("message", ""),
            "suggestion": {
                "unknown_citekey": "Geçersiz atıf jetonlarını kasadaki gerçek citekey'lerle eşleştirin.",
                "unsupported_inline_citation": "Kaynağı olmayan bu atıfları kaldırın veya kasadan doğru kaynağı atayın.",
                "out_of_range_number": "Atıf numaralarını kaynakça sırasına göre yeniden numaralayın.",
                "unused_reference": "Kullanılmayan kaynağı metinde anlamlı bir yerde atıflayın ya da kaynakçadan çıkarın.",
                "pending_tokens": "Atıf jetonlarını seçilen dergi formatına dönüştürün.",
            }.get(finding.get("type"), "Atıf denetimi bulgusunu giderin."),
        })

    for pattern in style_analysis.get("flagged_patterns", []):
        if pattern["count"] >= 2 or pattern["weight"] >= 4:
            items.append({
                "persona": "language",
                "severity": "major" if pattern["weight"] >= 5 and pattern["count"] >= 2 else "minor",
                "section": "Genel Üslup",
                "quote": pattern["label"],
                "comment": f"'{pattern['label']}' ifadesi {pattern['count']} kez kullanılmış (yapay yazım izi).",
                "suggestion": pattern["suggestion"],
            })

    metrics = style_analysis.get("metrics", {})
    if metrics.get("sentences", 0) >= 6 and metrics.get("burstiness_cv", 1) < 0.25:
        items.append({
            "persona": "language",
            "severity": "major",
            "section": "Genel Üslup",
            "quote": f"Cümle uzunluğu ritmi CV={metrics.get('burstiness_cv')}",
            "comment": "Cümle uzunlukları neredeyse tekdüze; bu, makine yazımının en belirgin işaretidir.",
            "suggestion": "Kısa (8-12 kelime) ve uzun (25-35 kelime) cümleleri bilinçli olarak karıştırın.",
        })

    for item in style_analysis.get("connective_overuse", []):
        items.append({
            "persona": "language",
            "severity": "minor",
            "section": "Genel Üslup",
            "quote": item["connective"],
            "comment": f"'{item['connective']}' bağlacı {item['count']} kez tekrarlanmış.",
            "suggestion": f"Bir kısmını {', '.join(item['alternatives'])} ile değiştirin veya silin.",
        })

    for i, item in enumerate(items, 1):
        item["id"] = f"det-r{round_number}-{i}"
        item["source"] = "deterministic"
        item["status"] = "open"
    return items


async def run_persona(
    persona_key: str,
    draft: str,
    style_brief: str,
    citation_brief: str,
    model: Optional[str] = None,
    provider: str = "ollama",
    target_journal: str = "",
    language: str = "tr",
    focus: str = "",
    max_tokens: int = 2048,
) -> Dict:
    """Tek bir hakem personasını çalıştırır; hata olursa deterministik moda düşer."""
    from config import settings
    from backend.models.model_manager import model_manager

    model = model or settings.OLLAMA_JUDGE_MODEL
    persona = REVIEW_PERSONAS.get(persona_key) or REVIEW_PERSONAS["skeptic"]
    messages = build_persona_messages(
        persona_key=persona_key, draft=draft, target_journal=target_journal,
        language=language, focus=focus, style_brief=style_brief, citation_brief=citation_brief,
    )

    try:
        raw = await model_manager.generate(
            provider=provider, model=model, messages=messages,
            temperature=0.3, max_tokens=max_tokens, stream=False,
        )
        parsed = parse_review_json(raw)
    except Exception as e:
        parsed = {}
        print(f"[ReviewerPanel] {persona_key} hata: {e}")

    degraded = not parsed
    if degraded:
        parsed = {
            "summary": "Model yanıtı alınamadı; bu hakem için yalnızca deterministik bulgular raporlanıyor.",
            "scores": {"novelty": 3, "methodology": 3, "clarity": 3, "contribution": 3},
            "recommendation": "minor_revision",
            "major_issues": [],
            "minor_issues": [],
        }

    return {
        "persona": persona_key,
        "label": persona["label"],
        "focus": persona["focus"],
        "degraded": degraded,
        **parsed,
    }


def _normalize_personas(personas) -> List[str]:
    """Persona listesini doğrular ('a,b' metni veya liste kabul eder)."""
    if not personas:
        return list(DEFAULT_PERSONAS)
    if isinstance(personas, str):
        personas = [p.strip() for p in personas.split(",") if p.strip()]
    valid = [p for p in personas if p in REVIEW_PERSONAS]
    return valid or list(DEFAULT_PERSONAS)


def _collect_items(persona_report: Dict, round_number: int) -> List[Dict]:
    """Bir hakem raporundaki maddeleri id'li hale getirir."""
    items: List[Dict] = []
    persona = persona_report["persona"]
    for severity, key in (("major", "major_issues"), ("minor", "minor_issues")):
        for issue in persona_report.get(key) or []:
            items.append({
                "id": f"{persona}-r{round_number}-{len(items) + 1}",
                "persona": persona,
                "persona_label": persona_report.get("label", persona),
                "severity": severity,
                "section": issue.get("section", ""),
                "quote": issue.get("quote", ""),
                "comment": issue.get("comment", ""),
                "suggestion": issue.get("suggestion", ""),
                "source": "model",
                "status": "open",
            })
    return items


def bind_item_evidence(items: List[Dict], draft: str, refs: Optional[List[Dict]] = None) -> None:
    """Her bulgunun taslaktaki doğrulanabilir alıntı konumunu ekler.

    Model alıntısı metinde bulunamazsa bunu açıkça işaretler; modelin bulguya
    kaynak kanıtı uydurduğu varsayılmaz. Eşleşen pasajdaki citekey jetonları
    yalnızca proje kasasında gerçekten bulunan kaynaklara bağlanır.
    """
    draft = draft or ""
    refs_by_key = {str(ref.get("citekey") or ""): ref for ref in refs or []}
    for item in items:
        quote = str(item.get("quote") or "")
        span = find_quote_span(draft, quote)
        evidence = {
            "kind": "manuscript_quote",
            "quote": quote,
            "matched": bool(span),
            "references": [],
        }
        if not span:
            evidence["warning"] = "Hakem alıntısı taslakta doğrulanamadı."
            item["evidence"] = evidence
            continue

        start, end = span
        paragraph_start = draft.rfind("\n\n", 0, start)
        paragraph_start = 0 if paragraph_start < 0 else paragraph_start + 2
        paragraph_end = draft.find("\n\n", end)
        paragraph_end = len(draft) if paragraph_end < 0 else paragraph_end
        passage = draft[paragraph_start:paragraph_end]
        evidence.update({
            "start": start,
            "end": end,
            "passage": passage[:500],
        })
        seen = set()
        for token in CITEKEY_TOKEN.finditer(passage):
            citekey, page = token.group(1), (token.group(2) or "").strip()
            identity = (citekey, page)
            if identity in seen:
                continue
            seen.add(identity)
            reference = refs_by_key.get(citekey)
            evidence["references"].append({
                "citekey": citekey,
                "page": page,
                "known": bool(reference),
                "title": str((reference or {}).get("title") or ""),
            })
        item["evidence"] = evidence


async def run_panel(
    draft: str,
    refs: Optional[List[Dict]] = None,
    style_key: str = "ieee",
    personas=None,
    model: Optional[str] = None,
    provider: str = "ollama",
    target_journal: str = "",
    language: str = "tr",
    focus: str = "",
    round_number: int = 1,
    style_profile: Optional[str] = None,
    style_analysis: Optional[Dict] = None,
    citation_audit: Optional[Dict] = None,
    max_parallel: int = 4,
) -> Dict:
    """
    Seçilen hakem personalarını paralel çalıştırır ve birleşik rapor üretir.

    Deterministik bulgular (stil + atıf denetimi) her zaman rapora eklenir;
    model erişilemese de panel kullanılabilir kalır.
    """
    from config import settings

    draft = draft or ""
    refs = refs or []

    analysis = style_analysis or analyze_style(
        draft, style_profile or settings.DEFAULT_STYLE_PROFILE
    )
    audit = citation_audit or audit_citations(draft, refs, style_key)

    style_brief = format_style_brief(analysis)
    citation_brief = format_citation_brief(audit)

    persona_keys = _normalize_personas(personas)
    semaphore = asyncio.Semaphore(max(1, max_parallel))

    async def _limited(key: str) -> Dict:
        async with semaphore:
            return await run_persona(
                persona_key=key, draft=draft, style_brief=style_brief,
                citation_brief=citation_brief, model=model, provider=provider,
                target_journal=target_journal, language=language, focus=focus,
            )

    results = await asyncio.gather(*[_limited(k) for k in persona_keys], return_exceptions=True)

    persona_reports: List[Dict] = []
    items: List[Dict] = []
    for key, result in zip(persona_keys, results):
        if isinstance(result, Exception):
            print(f"[ReviewerPanel] {key} çalıştırılamadı: {result}")
            continue
        persona_reports.append(result)
        items.extend(_collect_items(result, round_number))

    items.extend(deterministic_items(analysis, audit, round_number))
    bind_item_evidence(items, draft, refs)

    severity_counts = {
        "major": sum(1 for i in items if i["severity"] == "major"),
        "minor": sum(1 for i in items if i["severity"] == "minor"),
    }

    recommendations = [
        r.get("recommendation", "minor_revision") for r in persona_reports
    ] or ["minor_revision"]
    overall = max(recommendations, key=lambda r: _RECOMMENDATION_SEVERITY.get(r, 1))
    if severity_counts["major"] > 0 and _RECOMMENDATION_SEVERITY.get(overall, 1) < 2:
        overall = "major_revision"

    score_keys = ("novelty", "methodology", "clarity", "contribution")
    mean_scores = {
        key: round(
            sum((r.get("scores") or {}).get(key, 3) for r in persona_reports)
            / max(1, len(persona_reports)), 2,
        )
        for key in score_keys
    }

    return {
        "round": round_number,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "target_journal": target_journal,
        "language": language,
        "style_key": style_key,
        "style_profile": analysis.get("profile"),
        "personas": persona_reports,
        "items": items,
        "summary": {
            "recommendation": overall,
            "recommendation_label": {
                "accept": "Kabul", "minor_revision": "Küçük revizyon",
                "major_revision": "Büyük revizyon", "reject": "Red",
            }.get(overall, overall),
            "major_count": severity_counts["major"],
            "minor_count": severity_counts["minor"],
            "persona_count": len(persona_reports),
            "mean_scores": mean_scores,
            "degraded_personas": [
                r["persona"] for r in persona_reports if r.get("degraded")
            ],
        },
        "objective_checks": {
            "style": {
                "ai_trace_score": analysis.get("ai_trace_score"),
                "risk_level": analysis.get("risk_level"),
                "metrics": analysis.get("metrics"),
            },
            "citations": {
                "score": audit.get("score"),
                "counts": audit.get("counts"),
                "findings": audit.get("findings"),
            },
        },
    }


def save_report(project_id: str, report: Dict, label: Optional[str] = None) -> str:
    """Hakem raporunu kasanın reviews/ klasörüne yazar."""
    from backend.projects.project_store import project_store

    label = label or f"round{report.get('round', 1)}"
    rel = f"reviews/{label}_report.json"
    path = project_store.sub_path(project_id, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return rel


def load_report(project_id: str, label: str) -> Optional[Dict]:
    """Daha önce kaydedilmiş bir hakem raporunu okur."""
    from backend.projects.project_store import project_store

    path = project_store.sub_path(project_id, "reviews", f"{label}_report.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None
