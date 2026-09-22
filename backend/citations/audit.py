"""
Atıf Denetimi - Metindeki atıfları kasadaki referanslarla karşılaştırır.

Bu denetim, LLM'in kaynağı olmayan bir atıf uydurmasını (halüsinasyon)
veya kasadaki bir kaynağın atıfsız kalmasını tespit eder. Hakem paneli ve
kalite kontrol katmanı bu bulguları kullanır.
"""
import asyncio
import json
import re
from typing import Dict, List, Optional

from backend.citations.styles import CITEKEY_TOKEN, family_names, get_style

# (Krizan & De Cooman, 2015) / (Speer et al., 2003, p. 45) / (Krizan vd. 2015)
AUTHOR_DATE_INLINE = re.compile(
    r"\(([A-ZÇĞİÖŞÜ][\wÇĞİÖŞÜçğıöşü\-']+)"
    r"(?:\s+(?:et\s+al\.?|vd\.?|and\s+[A-Z][\w\-]+|&\s*[A-Z][\w\-]+))?"
    r",?\s*((?:19|20)\d{2})[a-z]?[,)]"
)

# [3] / [3, p. 45] / [3-5] / [3, 7]
NUMERIC_INLINE = re.compile(r"\[(\d{1,3})(?:\s*(?:[,\-–]|,\s*p{1,2}\.)\s*\d{1,3})*\]")
CLAIM_SENTENCE = re.compile(r"[^.!?]+[.!?]", re.U)
MEASUREMENT = re.compile(
    r"(?P<value>\d+(?:[.,]\d+)?)\s*(?P<unit>vol\.?%|at\.?%|%|gpa|mpa|°c|\bc\b|\bk\b|fold|kat)",
    re.I,
)
EXPLICIT_NEGATIONS = {"not", "no", "never", "değil", "degil", "yok", "hiç", "hic"}


def _claim_tokens(text: str) -> set:
    """Normalize content words for a conservative lexical evidence check."""
    cleaned = CITEKEY_TOKEN.sub("", text or "").lower()
    return {
        token for token in re.findall(r"[a-zçğıöşü]{4,}", cleaned, re.I)
        if token not in {"olan", "olarak", "için", "this", "that", "with"}
    }


def _measurements(text: str) -> Dict[str, set]:
    """Metindeki açık sayısal ölçüleri karşılaştırılabilir biçimde çıkarır."""
    values: Dict[str, set] = {}
    for match in MEASUREMENT.finditer(CITEKEY_TOKEN.sub("", text or "")):
        unit = match.group("unit").lower().replace(".", "").replace(" ", "")
        if unit == "c":
            unit = "°c"
        try:
            value = round(float(match.group("value").replace(",", ".")), 6)
        except ValueError:
            continue
        values.setdefault(unit, set()).add(value)
    return values


def _has_explicit_negation(text: str) -> bool:
    words = set(re.findall(r"[a-zçğıöşü]+", CITEKEY_TOKEN.sub("", text or "").lower(), re.I))
    return bool(words & EXPLICIT_NEGATIONS)


def _explicit_conflicts(claim: str, evidence: str) -> List[Dict]:
    """Yalnızca kesin sinyalleri çelişki diye işaretler.

    Bu işlev çıkarım yapmaz: tekil ve aynı birimli sayısal değerlerin farklı
    olması veya ortak içerik üzerinde açık olumsuzlama farkı gerekir.
    """
    conflicts: List[Dict] = []
    claim_measures = _measurements(claim)
    evidence_measures = _measurements(evidence)
    for unit in claim_measures.keys() & evidence_measures.keys():
        claim_values, evidence_values = claim_measures[unit], evidence_measures[unit]
        if len(claim_values) == len(evidence_values) == 1 and claim_values != evidence_values:
            conflicts.append({
                "kind": "numeric_mismatch",
                "unit": unit,
                "claim_value": next(iter(claim_values)),
                "evidence_value": next(iter(evidence_values)),
            })

    shared_terms = (_claim_tokens(claim) & _claim_tokens(evidence)) - EXPLICIT_NEGATIONS
    if shared_terms and _has_explicit_negation(claim) != _has_explicit_negation(evidence):
        conflicts.append({
            "kind": "explicit_negation_mismatch",
            "shared_terms": sorted(shared_terms)[:8],
        })
    return conflicts


def cited_claims(body_text: str) -> List[Dict]:
    """Atıf jetonu içeren cümleleri, kaynak sorgusu için ayrıştırır."""
    sentence_text = re.sub(r"\b(vol|at)\.(?=%)", r"\1", body_text or "", flags=re.I)
    claims = []
    for sentence in CLAIM_SENTENCE.findall(sentence_text):
        keys = [match.group(1) for match in CITEKEY_TOKEN.finditer(sentence)]
        if keys:
            claims.append({"sentence": sentence.strip(), "citekeys": list(dict.fromkeys(keys))})
    return claims


def _evidence_link(citekey: str, chunk: Dict, overlap: float) -> Dict:
    """Seçilen kanıt parçasının kullanıcıya gösterilebilecek konum bilgisini verir."""
    metadata = chunk.get("metadata") or {}
    return {
        "citekey": citekey,
        "excerpt": (chunk.get("text") or "")[:500],
        "page": str(metadata.get("page") or ""),
        "section": str(metadata.get("section") or ""),
        "source_file": str(metadata.get("source_file") or ""),
        "overlap": round(overlap, 3),
        "distance": chunk.get("distance"),
    }


def audit_claim_support(
    body_text: str,
    evidence_by_citekey: Optional[Dict[str, List[Dict]]] = None,
) -> Dict:
    """Cited claims için şeffaf, ihtiyatlı kanıt sinyalleri üretir.

    Bu bir bilimsel doğruluk veya tam anlamsal çıkarım motoru değildir. Yalnızca
    sözcük örtüşmesini ve açık sayı/olumsuzlama çelişkilerini gösterir.
    """
    evidence_by_citekey = evidence_by_citekey or {}
    claims = []
    for parsed_claim in cited_claims(body_text):
        sentence = parsed_claim["sentence"]
        keys = parsed_claim["citekeys"]
        claim_words = _claim_tokens(sentence)
        evidence_words = set()
        conflicts: List[Dict] = []
        evidence_links: List[Dict] = []
        for key in keys:
            candidates = []
            for chunk in evidence_by_citekey.get(key, []):
                evidence_text = chunk.get("text", "")
                chunk_words = _claim_tokens(evidence_text)
                evidence_words.update(chunk_words)
                chunk_overlap = len(claim_words & chunk_words) / max(1, len(claim_words))
                candidates.append((chunk_overlap, chunk))
                for conflict in _explicit_conflicts(sentence, evidence_text):
                    conflicts.append({
                        **conflict,
                        "citekey": key,
                        "evidence_excerpt": evidence_text[:300],
                    })
            if candidates:
                candidates.sort(
                    key=lambda item: (
                        -item[0],
                        item[1].get("distance")
                        if isinstance(item[1].get("distance"), (int, float))
                        else float("inf"),
                    )
                )
                evidence_links.append(_evidence_link(key, candidates[0][1], candidates[0][0]))
        overlap = len(claim_words & evidence_words) / max(1, len(claim_words))
        status = "contradicted" if conflicts else "supported" if overlap >= 0.18 else "uncertain"
        claims.append({
            "sentence": sentence.strip(),
            "citekeys": keys,
            "overlap": round(overlap, 3),
            "status": status,
            "conflicts": conflicts,
            "evidence_links": evidence_links,
        })

    uncertain = [claim for claim in claims if claim["status"] == "uncertain"]
    contradicted = [claim for claim in claims if claim["status"] == "contradicted"]
    return {
        "status": "contradicted" if contradicted else "uncertain" if uncertain else "supported" if claims else "not_checked",
        "claims_checked": len(claims),
        "uncertain_claims": uncertain,
        "contradicted_claims": contradicted,
        "claims": claims,
        "method": "lexical_overlap_and_explicit_conflict_cues",
        "evidence_linking": "best_candidate_per_citekey",
        "limitations": (
            "Kanıt parçaları iddia metniyle vektör arama sonucunda seçilebilir; bu denetim "
            "anlamsal çıkarım veya bilimsel doğrulama değildir. Yalnızca sözcük örtüşmesi "
            "ile açık sayı/olumsuzlama uyuşmazlıklarını işaretler."
        ),
    }


async def semantic_claim_review(
    claim_report: Dict,
    model: Optional[str],
    provider: str = "ollama",
    max_claims: int = 12,
) -> Dict:
    """Seçilen kanıt alıntıları üzerinde dar kapsamlı anlamsal inceleme yapar.

    Bu inceleme yalnızca kullanıcı bunu istediğinde model çağırır. Modelin yeni
    olgu eklemesi engellenir; kanıt yetersizse ``uncertain`` döndürmesi istenir.
    Yanıt geçersiz veya model erişilemezse sonucumuz "destekleniyor" olmaz.
    """
    from backend.models.model_manager import model_manager

    allowed = {"supported", "contradicted", "uncertain"}
    selected = list((claim_report or {}).get("claims") or [])[:max(0, max_claims)]
    semaphore = asyncio.Semaphore(2)

    async def review_one(position: int, claim: Dict) -> Dict:
        links = list(claim.get("evidence_links") or [])[:3]
        base = {
            "claim_index": position,
            "sentence": str(claim.get("sentence") or ""),
            "evidence_count": len(links),
        }
        if not links:
            return {
                **base, "verdict": "uncertain",
                "reason": "Bu iddia için seçilmiş kaynak alıntısı yok.",
            }
        excerpts = "\n\n".join(
            f"[EVIDENCE {number}] citekey={link.get('citekey', '')} page={link.get('page', '')}\n"
            f"{str(link.get('excerpt') or '')[:700]}"
            for number, link in enumerate(links, 1)
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a conservative academic claim-evidence reviewer. "
                    "Use ONLY the supplied evidence excerpts. Do not add facts, do not infer "
                    "beyond the excerpts, and choose uncertain when evidence is incomplete. "
                    "Return JSON only: {\"verdict\": \"supported|contradicted|uncertain\", "
                    "\"reason\": \"maximum 240 characters\"}."
                ),
            },
            {
                "role": "user",
                "content": f"CLAIM:\n{base['sentence']}\n\nEVIDENCE EXCERPTS:\n{excerpts}",
            },
        ]
        try:
            async with semaphore:
                raw = await model_manager.generate(
                    provider=provider, model=model, messages=messages,
                    temperature=0, max_tokens=180, stream=False,
                )
            match = re.search(r"\{[\s\S]*?\}", raw or "")
            parsed = json.loads(match.group()) if match else {}
            verdict = str(parsed.get("verdict") or "").strip().lower()
            reason = str(parsed.get("reason") or "").strip()
            if verdict not in allowed:
                raise ValueError("Geçerli karar alanı bulunamadı.")
            return {
                **base, "verdict": verdict,
                "reason": reason[:240] or "Model gerekçe üretmedi.",
            }
        except Exception as exc:
            return {
                **base, "verdict": "uncertain", "unavailable": True,
                "reason": f"Anlamsal inceleme tamamlanamadı: {str(exc)[:180]}",
            }

    claims = await asyncio.gather(*[
        review_one(index, claim) for index, claim in enumerate(selected)
    ])
    verdicts = {item["verdict"] for item in claims}
    status = (
        "contradicted" if "contradicted" in verdicts else
        "uncertain" if "uncertain" in verdicts else
        "supported" if "supported" in verdicts else "not_checked"
    )
    return {
        "requested": True,
        "status": status,
        "claims_checked": len(claims),
        "claims": claims,
        "method": "constrained_model_evidence_entailment",
        "limitations": (
            "Bu, yalnızca seçilen alıntılarla sınırlı model destekli bir anlam denetimidir; "
            "bilimsel doğruluk veya sistematik derleme hükmü değildir."
        ),
    }


def _ref_keys(refs: List[Dict]) -> tuple:
    """Referanslardan (aile,yıl) ve aile adı kümelerini üretir."""
    pairs, families = set(), set()
    for ref in refs:
        year = str(ref.get("year") or "")
        for fam in family_names(ref):
            families.add(fam.lower())
            if year:
                pairs.add((fam.lower(), year))
    return pairs, families


def audit_citations(body_text: str, refs: List[Dict], style_key: str = "ieee") -> Dict:
    """
    Metni kasadaki referanslara karşı denetler.

    Dönen sözlük:
        score, ok, pending_tokens, unknown_citekeys,
        unsupported_inline_citations, unused_references,
        out_of_range_numbers, findings, counts
    """
    text = body_text or ""
    refs = refs or []
    _, style_cfg = get_style(style_key)
    numbered = style_cfg["mode"] in ("numeric", "note")

    pairs, families = _ref_keys(refs)
    known_keys = {r.get("citekey") for r in refs if r.get("citekey")}

    findings: List[Dict] = []

    # 1) Dönüştürülmemiş jetonlar
    pending = [m.group(1) for m in CITEKEY_TOKEN.finditer(text)]
    if pending:
        findings.append({
            "severity": "minor", "type": "pending_tokens",
            "message": f"{len(pending)} adet atıf jetonu henüz formata dönüştürülmedi.",
            "evidence": ", ".join(sorted(set(pending))[:8]),
        })

    # 2) Kasadaki kaynağa karşılık gelmeyen jetonlar
    unknown = sorted({k for k in pending if k not in known_keys})
    if unknown:
        findings.append({
            "severity": "major", "type": "unknown_citekey",
            "message": "Metinde kasadaki hiçbir kaynağa karşılık gelmeyen atıf anahtarı var.",
            "evidence": ", ".join(unknown[:8]),
        })

    # 3) Kaynağı olmayan yazar-tarih atıfları (uydurma atıf riski)
    unsupported: List[Dict] = []
    for match in AUTHOR_DATE_INLINE.finditer(text):
        surname, year = match.group(1), match.group(2)
        key = (surname.lower(), year)
        if key not in pairs and surname.lower() not in families:
            unsupported.append({"citation": match.group(0), "surname": surname, "year": year})

    if unsupported:
        findings.append({
            "severity": "major", "type": "unsupported_inline_citation",
            "message": f"{len(unsupported)} adet atıf kasadaki kaynaklarla eşleşmiyor (uydurma atıf riski).",
            "evidence": "; ".join(u["citation"] for u in unsupported[:5]),
        })

    # 4) Numaralı stillerde aralık dışı atıf numarası
    out_of_range: List[int] = []
    if numbered and refs:
        for match in NUMERIC_INLINE.finditer(text):
            for num in re.findall(r"\d{1,3}", match.group(0)):
                if int(num) > len(refs):
                    out_of_range.append(int(num))
        out_of_range = sorted(set(out_of_range))
        if out_of_range:
            findings.append({
                "severity": "major", "type": "out_of_range_number",
                "message": "Kaynakça boyutunu aşan atıf numaraları kullanılmış.",
                "evidence": ", ".join(str(n) for n in out_of_range[:8]),
            })

    # 5) Atıfsız kalan referanslar (bilgi amaçlı)
    cited = set()
    for match in CITEKEY_TOKEN.finditer(text):
        if match.group(1) in known_keys:
            cited.add(match.group(1))
    unused = [r.get("citekey") for r in refs
              if r.get("citekey") and r["citekey"] not in cited]
    if unused:
        findings.append({
            "severity": "minor", "type": "unused_reference",
            "message": f"{len(unused)} kaynak metinde hiç atıfla kullanılmadı (kaynakçada boşta duruyor).",
            "evidence": ", ".join(unused[:8]),
        })

    # ─── Puanlama ─────────────────────────────────────────────────────
    penalty = (
        len(unknown) * 12 + len(unsupported) * 10 + len(out_of_range) * 8
        + min(len(pending), 5) * 1 + min(len(unused), 5) * 0.5
    )
    score = max(0.0, round(100.0 - penalty, 1))

    return {
        "score": score,
        "ok": not (unknown or unsupported or out_of_range),
        "style": style_cfg["label"],
        "numbered": numbered,
        "pending_tokens": pending,
        "unknown_citekeys": unknown,
        "unsupported_inline_citations": unsupported,
        "unused_references": unused,
        "out_of_range_numbers": out_of_range,
        "findings": findings,
        "counts": {
            "references": len(refs),
            "cited": len(cited),
            "pending": len(pending),
            "unsupported": len(unsupported),
        },
    }
