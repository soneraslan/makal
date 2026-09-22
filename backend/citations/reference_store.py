"""
Referans Deposu - Kasa bazlı `references.json` yönetimi.

Her makalenin kaynak listesi kendi kasasında yaşar. Kaynakça üretimi ve
atıf dönüşümü yalnızca bu dosyayı kullanır; bu sayede seçilen dergi
formatında, uydurma içermeyen referanslar üretilir.
"""
import json
import os
import re
from typing import Dict, List, Optional, Tuple

from config import settings
from backend.projects.project_store import project_store

_ASCII_MAP = str.maketrans(
    {"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
     "Ç": "C", "Ğ": "G", "İ": "I", "Ö": "O", "Ş": "S", "Ü": "U",
     "é": "e", "è": "e", "á": "a", "à": "a", "ä": "a", "å": "a",
     "ø": "o", "ñ": "n", "ý": "y"}
)

_STOPWORDS = {
    "the", "a", "an", "of", "on", "in", "for", "and", "to", "with", "by",
    "from", "at", "as", "is", "are", "this", "that", "bir", "ve", "ile",
}


def ascii_clean(text: str) -> str:
    """Türkçe/aksanlı karakterleri ASCII karşılığına indirger."""
    return (text or "").translate(_ASCII_MAP)


def norm_title(title: str) -> str:
    """Başlığı karşılaştırma için normalize eder (dedupe amaçlı)."""
    t = ascii_clean(title or "").lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


def norm_doi(doi: str) -> str:
    """DOI'yi normalize eder (https://doi.org/ önekini temizler)."""
    d = (doi or "").strip().lower()
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", d)


class ReferenceStore:
    """Kasa bazlı referans kayıt deposu."""

    def __init__(self, store=None):
        self.store = store or project_store

    # ─── Dosya İşlemleri ──────────────────────────────────────────────
    def path(self, project_id: str) -> str:
        return self.store.sub_path(project_id, "references.json")

    def load(self, project_id: str) -> List[Dict]:
        """Kasanın referans listesini okur."""
        path = self.path(project_id)
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception as e:
            print(f"[ReferenceStore] references.json okunamadı: {e}")
            return []

    def save(self, project_id: str, refs: List[Dict]) -> List[Dict]:
        """Referans listesini diske yazar."""
        os.makedirs(os.path.dirname(self.path(project_id)), exist_ok=True)
        with open(self.path(project_id), "w", encoding="utf-8") as f:
            json.dump(refs, f, ensure_ascii=False, indent=2)
        return refs

    # ─── Sorgu ────────────────────────────────────────────────────────
    def list(self, project_id: str) -> List[Dict]:
        refs = self.load(project_id)
        return sorted(refs, key=lambda r: (r.get("citekey") or "").lower())

    def get(self, project_id: str, citekey: str) -> Optional[Dict]:
        for ref in self.load(project_id):
            if ref.get("citekey") == citekey:
                return ref
        return None

    def get_many(self, project_id: str, citekeys: List[str]) -> List[Dict]:
        wanted = set(citekeys or [])
        return [r for r in self.load(project_id) if r.get("citekey") in wanted]

    def find_duplicate(self, refs: List[Dict], ref: Dict) -> Optional[Dict]:
        """DOI veya başlık+yıl eşleşmesiyle mükerrer kaydı bulur."""
        doi = norm_doi(ref.get("doi", ""))
        title = norm_title(ref.get("title", ""))
        year = str(ref.get("year") or "")

        for existing in refs:
            existing_doi = norm_doi(existing.get("doi", ""))
            if doi and existing_doi and doi == existing_doi:
                return existing
            if title and norm_title(existing.get("title", "")) == title:
                if not year or not existing.get("year") or str(existing.get("year")) == year:
                    return existing
        return None

    # ─── Citekey Üretimi ──────────────────────────────────────────────
    def make_citekey(self, project_id: str, ref: Dict) -> str:
        """
        'Krizan2015_QP' biçiminde benzersiz bir citekey üretir.
        Ad: ilk yazar soyadı + yıl + (başlıktan kısa anahtar kelime).
        """
        authors = ref.get("authors") or []
        first = ""
        if authors:
            a = authors[0]
            first = (a.get("family") if isinstance(a, dict) else str(a)) or ""
        first = re.sub(r"[^A-Za-z0-9]", "", ascii_clean(first.title()))

        year = re.sub(r"\D", "", str(ref.get("year") or "")) or "ty"

        keyword = ""
        for word in re.findall(r"[A-Za-z0-9ÇĞİÖŞÜçğıöşü]{4,}", ref.get("title") or ""):
            if word.lower() not in _STOPWORDS:
                keyword = re.sub(r"[^A-Za-z0-9]", "", ascii_clean(word.title()))[:12]
                break

        base = f"{first or 'Anonim'}{year}"
        if keyword:
            base = f"{base}_{keyword}"

        existing = {r.get("citekey") for r in self.load(project_id)}
        if base not in existing:
            return base
        i = 2
        while f"{base}_{i}" in existing:
            i += 1
        return f"{base}_{i}"

    # ─── Yazma / Güncelleme ───────────────────────────────────────────
    def add(self, project_id: str, ref: Dict, overwrite: bool = False) -> Tuple[Dict, bool]:
        """
        Referans ekler. Mükerrer kayıt varsa (DOI/başlık) mevcut kaydı döndürür.
        Returns: (ref, created)
        """
        refs = self.load(project_id)
        duplicate = self.find_duplicate(refs, ref)
        if duplicate:
            if overwrite:
                merged = {**duplicate, **{k: v for k, v in ref.items() if v}}
                refs = [merged if r.get("citekey") == duplicate.get("citekey") else r for r in refs]
                self.save(project_id, refs)
                return merged, False
            return duplicate, False

        ref = dict(ref)
        ref["citekey"] = ref.get("citekey") or self.make_citekey(project_id, ref)
        ref.setdefault("type", "journal-article")
        refs.append(ref)
        self.save(project_id, refs)
        return ref, True

    def add_many(self, project_id: str, new_refs: List[Dict]) -> Dict:
        """Çoklu referans ekler (kaynak yüklemede kullanılır)."""
        created, skipped = [], []
        for ref in new_refs or []:
            saved, is_new = self.add(project_id, ref)
            (created if is_new else skipped).append(saved)
        return {"created": created, "skipped": skipped}

    def update(self, project_id: str, citekey: str, fields: Dict) -> Optional[Dict]:
        """Bir referans kaydını günceller."""
        refs = self.load(project_id)
        updated = None
        for i, ref in enumerate(refs):
            if ref.get("citekey") == citekey:
                refs[i] = {**ref, **{k: v for k, v in fields.items() if k != "citekey"}}
                updated = refs[i]
                break
        if updated:
            self.save(project_id, refs)
        return updated

    def delete(self, project_id: str, citekey: str) -> bool:
        """Bir referansı siler."""
        refs = self.load(project_id)
        remaining = [r for r in refs if r.get("citekey") != citekey]
        if len(remaining) == len(refs):
            return False
        self.save(project_id, remaining)
        return True

    def delete_many(self, project_id: str, citekeys: List[str]) -> List[str]:
        """Birden fazla referansı tek seferde siler ve anahtarları döndürür."""
        wanted = {key for key in (citekeys or []) if key}
        refs = self.load(project_id)
        removed = [r.get("citekey") for r in refs if r.get("citekey") in wanted]
        if removed:
            self.save(project_id, [r for r in refs if r.get("citekey") not in wanted])
        return removed

    def delete_by_source(self, project_id: str, source_file: str) -> int:
        """Belirli bir kaynak dosyaya bağlı referansları siler."""
        refs = self.load(project_id)
        remaining = [r for r in refs if r.get("source_file") != source_file]
        removed = len(refs) - len(remaining)
        if removed:
            self.save(project_id, remaining)
        return removed

    # ─── İçe Aktarma / Dışa Aktarma ───────────────────────────────────
    def import_bibtex(self, project_id: str, text: str) -> Dict:
        """BibTeX metnini ayrıştırıp kasaya ekler."""
        return self.add_many(project_id, parse_bibtex(text))

    def import_ris(self, project_id: str, text: str) -> Dict:
        """RIS metnini ayrıştırıp kasaya ekler."""
        return self.add_many(project_id, parse_ris(text))

    def export_bibtex(self, project_id: str) -> str:
        """Kasanın referanslarını BibTeX olarak dışa aktarır."""
        return to_bibtex(self.load(project_id))


# ─── BibTeX Ayrıştırma ────────────────────────────────────────────────
_BIB_START = re.compile(r"@(\w+)\s*\{")


def _parse_bib_fields(body: str) -> Dict[str, str]:
    """BibTeX gövdesindeki alanları dengeli parantez gözeterek ayrıştırır."""
    fields: Dict[str, str] = {}
    i = 0
    while i < len(body):
        m = re.compile(r"([A-Za-z][\w\-]*)\s*=\s*").search(body, i)
        if not m:
            break
        name = m.group(1).lower()
        j = m.end()
        if j < len(body) and body[j] == "{":
            depth, k = 1, j + 1
            while k < len(body) and depth > 0:
                if body[k] == "{":
                    depth += 1
                elif body[k] == "}":
                    depth -= 1
                k += 1
            value, i = body[j + 1:k - 1], k
        elif j < len(body) and body[j] == '"':
            k = body.find('"', j + 1)
            k = len(body) if k < 0 else k
            value, i = body[j + 1:k], k + 1
        else:
            m2 = re.compile(r"[^,]+").match(body, j)
            value = m2.group(0) if m2 else ""
            i = j + len(value)
        fields[name] = " ".join(value.split())
    return fields


_BIB_TYPE_MAP = {
    "article": "journal-article",
    "inproceedings": "conference-paper",
    "conference": "conference-paper",
    "book": "book",
    "incollection": "book-chapter",
    "inbook": "book-chapter",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "techreport": "report",
    "misc": "web",
}


def _bib_to_ref(entry_type: str, citekey: str, fields: Dict[str, str]) -> Dict:
    """BibTeX kaydını iç modele çevirir."""
    authors = [
        a.strip() for a in re.split(r"\s+and\s+", fields.get("author", "")) if a.strip()
    ]
    return {
        "citekey": re.sub(r"[^A-Za-z0-9_\-\.]", "", citekey) or None,
        "type": _BIB_TYPE_MAP.get(entry_type.lower(), "journal-article"),
        "authors": authors,
        "year": fields.get("year", ""),
        "title": fields.get("title", ""),
        "journal": fields.get("journal") or fields.get("booktitle", ""),
        "volume": fields.get("volume", ""),
        "issue": fields.get("number", ""),
        "pages": fields.get("pages", ""),
        "doi": fields.get("doi", ""),
        "url": fields.get("url", ""),
        "publisher": fields.get("publisher", ""),
        "school": fields.get("school", ""),
    }


def parse_bibtex(text: str) -> List[Dict]:
    """BibTeX metnini referans listesine çevirir."""
    refs: List[Dict] = []
    for m in _BIB_START.finditer(text or ""):
        entry_type = m.group(1)
        start = m.end()
        depth, i = 1, start
        while i < len(text) and depth > 0:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        body = text[start:i - 1] if depth == 0 else text[start:]
        key, _, fields_body = body.partition(",")
        ref = _bib_to_ref(entry_type, key.strip(), _parse_bib_fields(fields_body))
        if ref.get("title") or ref.get("authors"):
            refs.append(ref)
    return refs


# ─── RIS ──────────────────────────────────────────────────────────────
_RIS_TYPE_MAP = {
    "JOUR": "journal-article", "CPAPER": "conference-paper", "CONF": "conference-paper",
    "BOOK": "book", "CHAP": "book-chapter", "THES": "thesis", "RPRT": "report",
    "ELEC": "web", "GEN": "journal-article",
}


def _ris_keys(pairs: List[Tuple[str, str]]) -> Dict[str, List[str]]:
    """RIS satırlarını etiket -> değerler sözlüğüne çevirir."""
    out: Dict[str, List[str]] = {}
    for tag, value in pairs:
        out.setdefault(tag, []).append(value)
    return out


def _ris_to_ref(pairs: List[Tuple[str, str]]) -> Optional[Dict]:
    """Tek bir RIS kaydını iç modele çevirir."""
    if not pairs:
        return None
    data = _ris_keys(pairs)

    def first(*tags: str) -> str:
        for tag in tags:
            if data.get(tag):
                return data[tag][0]
        return ""

    start_page = first("SP", "BP")
    end_page = first("EP")
    pages = f"{start_page}-{end_page}" if start_page and end_page else start_page

    ref = {
        "type": _RIS_TYPE_MAP.get(first("TY").upper(), "journal-article"),
        "authors": data.get("AU", []) + data.get("A1", []),
        "year": first("PY", "DA", "Y1")[:4],
        "title": first("TI", "T1"),
        "journal": first("JO", "JF", "JA", "T2"),
        "volume": first("VL"),
        "issue": first("IS"),
        "pages": pages,
        "doi": first("DO"),
        "url": first("UR"),
        "publisher": first("PB"),
    }
    if not (ref["title"] or ref["authors"]):
        return None
    return ref


def parse_ris(text: str) -> List[Dict]:
    """RIS metnini referans listesine çevirir."""
    refs: List[Dict] = []
    pairs: List[Tuple[str, str]] = []

    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        match = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", line)
        if not match:
            continue
        tag, value = match.group(1), match.group(2).strip()
        if tag == "ER":
            ref = _ris_to_ref(pairs)
            if ref:
                refs.append(ref)
            pairs = []
            continue
        pairs.append((tag, value))

    ref = _ris_to_ref(pairs)
    if ref:
        refs.append(ref)
    return refs


# ─── BibTeX Dışa Aktarma ──────────────────────────────────────────────
def _bib_author_field(ref: Dict) -> str:
    parts = []
    for a in ref.get("authors") or []:
        if isinstance(a, dict):
            family = a.get("family", "")
            given = a.get("given", "")
            parts.append(f"{family}, {given}".strip().rstrip(",") if given else family)
        else:
            parts.append(str(a))
    return " and ".join(p for p in parts if p)


def to_bibtex(refs: List[Dict]) -> str:
    """Referansları BibTeX biçimine çevirir."""
    blocks: List[str] = []
    for ref in refs or []:
        rtype = ref.get("type", "journal-article")
        entry = "article" if rtype == "journal-article" else (
            "inproceedings" if rtype == "conference-paper" else (
                "book" if rtype == "book" else (
                    "phdthesis" if rtype == "thesis" else "misc"
                )
            )
        )
        fields = [
            ("author", _bib_author_field(ref)),
            ("title", ref.get("title", "")),
            ("journal", ref.get("journal", "")),
            ("year", str(ref.get("year") or "")),
            ("volume", str(ref.get("volume") or "")),
            ("number", str(ref.get("issue") or "")),
            ("pages", str(ref.get("pages") or "")),
            ("publisher", ref.get("publisher", "")),
            ("school", ref.get("school", "")),
            ("doi", ref.get("doi", "")),
            ("url", ref.get("url", "")),
        ]
        fields = [(k, v) for k, v in fields if v]
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields)
        blocks.append(f"@{entry}{{{ref.get('citekey', 'ref')},\n{body}\n}}")
    return "\n\n".join(blocks)


# Singleton
reference_store = ReferenceStore()