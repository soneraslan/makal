"""
Referans Meta Verisi Çıkarımı - Yüklenen belgeden künye bilgisi toplar.

PDF'lerden tam künye çıkarmak güvenilir olmadığı için burada sezgisel
(heuristic) bir çıkarım yapılır ve kullanıcı referans formundan düzeltebilir.
"""
import re
from typing import Dict, List, Optional

from backend.citations.reference_store import norm_doi
from backend.citations.styles import split_author_string

# Yaygın malzeme bilimi / metalurji dergileri (PDF metninde ve dosya adında aranır)
JOURNAL_HINTS: List[tuple] = [
    ("Materials Science and Engineering: A", r"materials\s+science\s*(?:&|and)?\s*engineering\s*:?\s*a"),
    ("Materials Science and Engineering", r"materials\s+science\s*(?:&|and)?\s*engineering"),
    ("Acta Materialia", r"acta\s+materialia"),
    ("Scripta Materialia", r"scripta\s+materialia"),
    ("Journal of Materials Science", r"journal\s+of\s+materials\s+science"),
    ("Metallurgical and Materials Transactions A", r"metallurgical\s+and\s+materials\s+transactions"),
    ("Materials Characterization", r"materials\s+characterization"),
    ("Materials Today Communications", r"materials\s+today\s+communications"),
    ("Materials & Design", r"materials\s*(?:&|and)\s*design"),
    ("ISIJ International", r"isij\s+international"),
    ("Steel Research International", r"steel\s+research\s+international"),
    ("Journal of Alloys and Compounds", r"journal\s+of\s+alloys\s+and\s+compounds"),
    ("International Journal of Plasticity", r"international\s+journal\s+of\s+plasticity"),
    ("Surface and Coatings Technology", r"surface\s+(?:and|&)\s+coatings\s+technology"),
    ("Journal of Iron and Steel Research", r"journal\s+of\s+iron\s+and\s+steel\s+research"),
    ("Materials Research Letters", r"materials\s+research\s+letters"),
    ("Journal of Materials Processing Technology", r"journal\s+of\s+materials\s+processing"),
    ("Acta Metallurgica Sinica", r"acta\s+metallurgica\s+sinica"),
]

_BAD_LINE_HINTS = (
    "abstract", "keyword", "http", "@", "received", "accepted", "available online",
    "university", "department", "institute", "issn", "doi:", "editor", "elsevier",
    "springer", "wiley", "copyright", "all rights reserved", "contents lists",
)


def _looks_like_name(value: str) -> bool:
    """Bir metin parçasının kişi adı olup olmadığını sezgisel olarak sınar."""
    s = (value or "").strip().strip(",;.")
    if not (2 <= len(s) <= 60) or re.search(r"\d", s):
        return False
    tokens = s.split()
    if not (1 <= len(tokens) <= 4):
        return False
    if not re.match(r"^[A-ZÇĞİÖŞÜ]", s):
        return False
    return all(re.fullmatch(r"[A-Za-zÇĞİÖŞÜçğıöşü\-'\.]+", t) for t in tokens)


def parse_authors(text: str) -> List[Dict[str, str]]:
    """
    Metnin baş kısmından yazar listesi çıkarır.
    'Krizan D, De Cooman BC' ve 'D. Krizan, B.C. De Cooman' biçimlerini destekler.
    """
    for line in (text or "")[:1500].splitlines():
        line = line.strip()
        if not line or len(line) > 250:
            continue
        low = line.lower()
        if any(hint in low for hint in _BAD_LINE_HINTS):
            continue
        if re.search(r"\b(19|20)\d{2}\b", line):
            continue

        parts = [p for p in re.split(r"\s+and\s+|\s*&\s*|\s*;\s*", line) if p.strip()]
        if len(parts) == 1:
            parts = [p for p in re.split(r"\s*,\s*", line) if p.strip()]

        names = [p for p in parts if _looks_like_name(p)]
        if len(names) >= 2:
            return [
                dict(zip(("family", "given"), split_author_string(n))) for n in names
            ]
    return []


def extract_doi(text: str) -> str:
    """Metinden DOI bulur."""
    match = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", text or "")
    if not match:
        return ""
    return norm_doi(match.group(1).rstrip(".,;"))


def extract_year(text: str, filename: str = "") -> str:
    """Yıl bilgisini dosya adından veya metinden bulur."""
    for source in (filename, text or ""):
        match = re.search(r"\b(19|20)\d{2}\b", source or "")
        if match:
            return match.group()
    return ""


def extract_pages_volume(text: str) -> Dict[str, str]:
    """Birinci sayfadan cilt / sayı / sayfa aralığı çıkarır."""
    sample = (text or "")[:4000]

    pages = ""
    page_match = re.search(r"\bpp?\.?\s*(\d{1,5})\s*[-–]\s*(\d{1,5})", sample)
    if page_match:
        pages = f"{page_match.group(1)}-{page_match.group(2)}"
    else:
        range_match = re.search(r"\b(\d{1,5})\s*[-–]\s*(\d{1,5})\b\s*\((?:19|20)\d{2}\)", sample)
        if range_match:
            pages = f"{range_match.group(1)}-{range_match.group(2)}"

    volume = ""
    vol_match = re.search(r"\b(?:vol\.?|volume)\s*(\d{1,5})", sample, re.I)
    if vol_match:
        volume = vol_match.group(1)

    issue = ""
    iss_match = re.search(r"\bno\.?\s*(\d{1,4})\b|\bissue\s*(\d{1,4})\b", sample, re.I)
    if iss_match:
        issue = iss_match.group(1) or iss_match.group(2) or ""

    return {"pages": pages, "volume": volume, "issue": issue}


def extract_journal(text: str, filename: str = "") -> str:
    """Dergi adını dosya adı ve metinden sezgisel olarak bulur."""
    haystack = f"{filename}\n{(text or '')[:3000]}"
    for name, pattern in JOURNAL_HINTS:
        if re.search(pattern, haystack, re.I):
            return name
    return ""


def extract_title(doc: Dict, filename: str = "") -> str:
    """Başlığı doküman metadata'sından, yoksa ilk anlamlı satırdan alır."""
    meta_title = (doc.get("metadata") or {}).get("title", "")
    if meta_title and len(meta_title) > 12:
        return meta_title.strip()

    for line in (doc.get("full_text") or "")[:800].splitlines():
        line = line.strip()
        if 15 < len(line) < 220 and not any(h in line.lower() for h in _BAD_LINE_HINTS):
            return line
    return filename.rsplit(".", 1)[0]


def build_reference(doc: Optional[Dict], filename: str, extra: Optional[Dict] = None) -> Dict:
    """
    Belge içeriğinden bir referans kaydı taslağı üretir.
    Kullanıcı bunu referans formunda düzenleyebilir.
    """
    full_text = (doc or {}).get("full_text", "") or ""
    meta = (doc or {}).get("metadata", {}) or {}
    vols = extract_pages_volume(full_text)

    detected_author = meta.get("author")
    if detected_author in (None, "", "Bilinmeyen"):
        detected_author = None
    detected_year = meta.get("year")
    if detected_year in (None, "", "t.y."):
        detected_year = None

    ref: Dict = {
        "type": "journal-article",
        "title": extract_title(doc or {}, filename),
        "authors": parse_authors(full_text) or ([detected_author] if detected_author else []),
        "year": extract_year(full_text, filename) or detected_year or "",
        "journal": extract_journal(full_text, filename),
        "volume": vols["volume"],
        "issue": vols["issue"],
        "pages": vols["pages"],
        "doi": extract_doi(full_text),
        "source_file": filename,
    }
    ref.update({k: v for k, v in (extra or {}).items() if v})
    return ref


async def enrich_with_llm(
    ref: Dict,
    first_page_text: str,
    model: Optional[str] = None,
    provider: str = "ollama",
) -> Dict:
    """
    Eksik künye alanlarını LLM ile tamamlamayı dener (isteğe bağlı).
    Model erişilemezse mevcut kayıt aynen döner.
    """
    import json as _json

    from backend.models.model_manager import model_manager

    missing = [k for k in ("title", "journal", "year", "doi", "pages") if not ref.get(k)]
    if not missing:
        return ref

    messages = [
        {"role": "system", "content": (
            "You extract bibliographic metadata from the first page of a scientific paper. "
            "Return ONLY a JSON object with keys: title, authors (list of 'Family, Given'), year, "
            "journal, volume, issue, pages, doi. Use empty strings when unknown. Never invent data."
        )},
        {"role": "user", "content": f"FIRST PAGE TEXT:\n{(first_page_text or '')[:4000]}\n\nJSON:"},
    ]

    try:
        raw = await model_manager.generate(
            provider=provider, model=model, messages=messages,
            temperature=0.1, max_tokens=600, stream=False,
        )
        match = re.search(r"\{[\s\S]*\}", raw or "")
        if not match:
            return ref
        data = _json.loads(match.group())
    except Exception as e:
        print(f"[Extractor] LLM zenginleştirme atlandı: {e}")
        return ref

    for key in ("title", "journal", "year", "volume", "issue", "pages", "doi"):
        if not ref.get(key) and data.get(key):
            ref[key] = str(data[key]).strip()
    if not ref.get("authors") and data.get("authors"):
        authors = data["authors"]
        ref["authors"] = authors if isinstance(authors, list) else [str(authors)]
    return ref