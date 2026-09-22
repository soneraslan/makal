"""Ajan rollerinin girdisini, kanıt kapsamını ve çıktı sözleşmesini görünür kılar."""
from typing import Dict, List

from backend.citations.styles import CITEKEY_TOKEN


ROLE_CONTRACTS = {
    "draft": {
        "inputs": ["research_topic", "research_objective"],
        "output": "tek satırlık akademik başlık veya düzenlenebilir bölüm iskeleti",
        "evidence": "konu/amaç girdisi; kaynak iddiası üretmez",
    },
    "writer": {
        "inputs": ["research_topic", "research_objective", "context_chunks"],
        "output": "hedef bölüm için Markdown düz metin",
        "evidence": "yalnızca bağlam parçalarındaki citekey jetonları",
    },
    "reviewer": {
        "inputs": ["draft", "references"],
        "output": "alıntılı, uygulanabilir hakem maddeleri",
        "evidence": "taslakta doğrulanabilen alıntı ve varsa o pasajdaki citekey",
    },
}


def writer_contract(section: str, context: Dict, output: str = "") -> Dict:
    """Bölüm ajanı için makine-okunur, bloklamayan çalışma sözleşmesi üretir."""
    role = "draft" if section == "title" else "writer"
    source = ROLE_CONTRACTS[role]
    chunks = list(context.get("context_chunks") or [])
    allowed = sorted({
        str((chunk.get("metadata") or {}).get("citekey") or "")
        for chunk in chunks
        if (chunk.get("metadata") or {}).get("citekey")
    })
    required_missing = [
        key for key in source["inputs"]
        if key != "context_chunks" and not str(context.get(key) or "").strip()
    ]
    cited = sorted({match.group(1) for match in CITEKEY_TOKEN.finditer(output or "")})
    out_of_scope = sorted(set(cited) - set(allowed))
    evidence_status = (
        "available" if allowed else
        "not_available"
    )
    status = "satisfied"
    warnings: List[str] = []
    if required_missing:
        status = "input_incomplete"
        warnings.append("Eksik zorunlu girdi: " + ", ".join(required_missing))
    if role == "writer" and not allowed:
        status = "limited_evidence" if status == "satisfied" else status
        warnings.append("Kasa bağlamında izinli citekey bulunamadı; kaynaklı olgu üretilmemeli.")
    if out_of_scope:
        status = "citation_scope_violation"
        warnings.append("Bağlam dışında citekey kullanıldı: " + ", ".join(out_of_scope))
    return {
        "role": role,
        "section": section,
        "input_contract": source["inputs"],
        "output_contract": source["output"],
        "evidence_contract": source["evidence"],
        "evidence_status": evidence_status,
        "allowed_citekeys": allowed,
        "cited_citekeys": cited,
        "out_of_scope_citekeys": out_of_scope,
        "status": status,
        "warnings": warnings,
    }


def reviewer_contract(draft: str, items: List[Dict]) -> Dict:
    """Hakem maddelerinin alıntı bağının özetini rapora ekler."""
    verified = sum(1 for item in items or [] if (item.get("evidence") or {}).get("matched"))
    unmatched = sum(1 for item in items or [] if (item.get("evidence") or {}).get("warning"))
    return {
        "role": "reviewer",
        "input_contract": ROLE_CONTRACTS["reviewer"]["inputs"],
        "output_contract": ROLE_CONTRACTS["reviewer"]["output"],
        "evidence_contract": ROLE_CONTRACTS["reviewer"]["evidence"],
        "draft_characters": len(draft or ""),
        "items": len(items or []),
        "verified_quotes": verified,
        "unverified_quotes": unmatched,
        "status": "satisfied" if not unmatched else "partially_verified",
    }
