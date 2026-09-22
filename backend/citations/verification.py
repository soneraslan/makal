"""İsteğe bağlı Crossref bibliyografik arama ve DOI doğrulaması.

Bu modül yalnızca uzaktaki kayıtla yerel kaydı karşılaştırır. Referans
deposuna yazmaz; olası düzeltmeler kullanıcının açık onayıyla ayrı bir
güncelleme işleminden geçmelidir.
"""
from typing import Dict, List
from urllib.parse import quote

import httpx

from backend.citations.reference_store import norm_doi, norm_title
from config import settings


class BibliographicServiceUnavailable(RuntimeError):
    """Crossref'e erişilemediğinde veya dış erişim politika gereği kapalıyken."""


def _message_year(message: Dict) -> str:
    for field in ("published-print", "published-online", "issued", "created"):
        parts = (message.get(field) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return ""


def _message_authors(message: Dict) -> List[str]:
    authors = []
    for author in message.get("author") or []:
        family = (author.get("family") or "").strip()
        given = (author.get("given") or "").strip()
        name = ", ".join(part for part in (family, given) if part)
        if name:
            authors.append(name)
    return authors


def crossref_reference(message: Dict) -> Dict:
    """Crossref work nesnesini uygulamanın taşınabilir referans şemasına çevirir."""
    titles = message.get("title") or []
    containers = message.get("container-title") or []
    return {
        "type": message.get("type") or "journal-article",
        "authors": _message_authors(message),
        "year": _message_year(message),
        "title": titles[0] if titles else "",
        "journal": containers[0] if containers else "",
        "volume": str(message.get("volume") or ""),
        "issue": str(message.get("issue") or ""),
        "pages": message.get("page") or "",
        "doi": norm_doi(message.get("DOI") or ""),
        "url": message.get("URL") or "",
        "source": "crossref",
    }


def compare_reference(local: Dict, remote: Dict) -> List[Dict]:
    """Dolu alanlardaki kesin bibliyografik farkları döndürür.

    Başlıkta normalize edilmiş eşitlik kullanılır. Yazar dizilişi farklı
    biçimlerde saklanabildiği için otomatik bir uyuşmazlık sinyali değildir.
    """
    differences = []
    for field in ("doi", "title", "year", "journal", "volume", "issue", "pages"):
        local_value = str(local.get(field) or "").strip()
        remote_value = str(remote.get(field) or "").strip()
        if not local_value or not remote_value:
            continue
        if field == "doi":
            equal = norm_doi(local_value) == norm_doi(remote_value)
        elif field == "title":
            equal = norm_title(local_value) == norm_title(remote_value)
        else:
            equal = local_value.casefold() == remote_value.casefold()
        if not equal:
            differences.append({"field": field, "local": local_value, "crossref": remote_value})
    return differences


class CrossrefClient:
    """Crossref REST API için küçük, yan etkisiz istemci."""

    base_url = "https://api.crossref.org/works"

    @staticmethod
    def _allow_external_lookup() -> None:
        if (settings.MODEL_POLICY or "hybrid").lower() == "local":
            raise BibliographicServiceUnavailable(
                "Yalnızca yerel politikada Crossref gibi dış bibliyografik servisler kapalıdır."
            )

    async def lookup_doi(self, doi: str) -> Dict:
        self._allow_external_lookup()
        clean_doi = norm_doi(doi)
        if not clean_doi:
            raise ValueError("DOI gerekli; DOI'siz kayıt için önce arama kullanın.")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{self.base_url}/{quote(clean_doi, safe='')}",
                    headers={"User-Agent": "makal-bibliography-verifier/1.0"},
                )
            if response.status_code == 404:
                raise BibliographicServiceUnavailable("DOI Crossref içinde bulunamadı.")
            response.raise_for_status()
            return crossref_reference(response.json().get("message") or {})
        except BibliographicServiceUnavailable:
            raise
        except httpx.HTTPError as exc:
            raise BibliographicServiceUnavailable(f"Crossref doğrulaması yapılamadı: {exc}") from exc

    async def verify(self, reference: Dict) -> Dict:
        remote = await self.lookup_doi(reference.get("doi") or "")
        differences = compare_reference(reference, remote)
        return {
            "status": "verified" if not differences else "mismatch",
            "method": "crossref_doi_lookup",
            "reference": remote,
            "differences": differences,
            "update_requires_confirmation": True,
        }

    async def search(self, query: str, limit: int = 10) -> List[Dict]:
        self._allow_external_lookup()
        query = (query or "").strip()
        if len(query) < 3:
            raise ValueError("Arama sorgusu en az 3 karakter olmalıdır.")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    self.base_url,
                    params={"query.bibliographic": query, "rows": max(1, min(limit, 20))},
                    headers={"User-Agent": "makal-bibliography-verifier/1.0"},
                )
            response.raise_for_status()
            return [crossref_reference(item) for item in (response.json().get("message") or {}).get("items") or []]
        except httpx.HTTPError as exc:
            raise BibliographicServiceUnavailable(f"Crossref araması yapılamadı: {exc}") from exc


crossref_client = CrossrefClient()
