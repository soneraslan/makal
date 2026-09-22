"""Kaynak kasasından doğrulanabilir literatür matrisi üreten rol ajanı."""
import re
from typing import Dict, List, Optional

from backend.projects.vault import vault_manager
from backend.rag.vector_store import vector_store


_WORD_RE = re.compile(r"[\wçğıöşüÇĞİÖŞÜ]{3,}")


def _tokens(text: str) -> set:
    return {token.lower() for token in _WORD_RE.findall(text or "")}


def _authors(ref: Dict) -> str:
    people = ref.get("authors") or []
    if not people:
        return "Anonim"
    first = people[0]
    if isinstance(first, dict):
        first = first.get("family") or first.get("given") or "Anonim"
    label = str(first)
    return f"{label} vd." if len(people) > 1 else label


class LiteratureMatrixAgent:
    """Literatür rolünün kaynak-kapsamlı ve modelden bağımsız ilk sürümü.

    Bu ajan kaynak metinlerini talimat olarak yorumlamaz, yalnızca künye,
    kullanıcının kasasındaki TL;DR ve kanıt parçalarını satırlara taşır. Böylece
    matris, model yorumu gerektirmeden denetlenebilir bir başlangıç sağlar.
    """

    def build_matrix(
        self,
        project_id: str,
        references: List[Dict],
        query: str = "",
        limit: int = 20,
    ) -> Dict:
        limit = max(1, min(int(limit or 20), 100))
        query_tokens = _tokens(query)
        index = {item.get("citekey"): item for item in vault_manager.context_index(project_id)}

        ranked = []
        for ref in references or []:
            citekey = ref.get("citekey")
            if not citekey:
                continue
            note = index.get(citekey, {})
            searchable = " ".join([
                ref.get("title", ""), ref.get("journal", ""),
                note.get("summary", ""), " ".join(note.get("tags", []) or []),
            ])
            score = len(query_tokens & _tokens(searchable)) if query_tokens else 0
            ranked.append((score, (ref.get("year") or ""), citekey, ref, note))

        ranked.sort(key=lambda item: (-item[0], str(item[1]), item[2]))
        rows = []
        for score, _year, citekey, ref, note in ranked[:limit]:
            chunks = []
            if query.strip():
                chunks = vector_store.search(
                    query, top_k=2, project_id=project_id, where={"citekey": citekey},
                )
            evidence = [{
                "text": chunk.get("text", "")[:500],
                "page": str(chunk.get("metadata", {}).get("page") or ""),
                "section": str(chunk.get("metadata", {}).get("section") or ""),
            } for chunk in chunks]
            rows.append({
                "citekey": citekey,
                "authors": _authors(ref),
                "year": str(ref.get("year") or "t.y."),
                "title": ref.get("title") or note.get("title") or citekey,
                "journal": ref.get("journal") or note.get("journal") or "",
                "tags": note.get("tags", []) or [],
                "summary": note.get("summary", ""),
                "note_path": note.get("note_path", ""),
                "relevance": score,
                "evidence": evidence,
            })

        markdown = self._as_markdown(rows)
        return {
            "project_id": project_id,
            "query": query,
            "rows": rows,
            "count": len(rows),
            "markdown": markdown,
            "method": "vault_metadata_and_retrieved_evidence",
            "limitations": (
                "Matris kaynak künyesi, kasadaki TL;DR ve seçilen kanıt parçalarını listeler; "
                "neden-sonuç veya bilimsel uzlaşı yorumu üretmez."
            ),
        }

    @staticmethod
    def _as_markdown(rows: List[Dict]) -> str:
        lines = [
            "## Literatür Matrisi", "",
            "| Kaynak | Başlık | Kasadaki özet | Kanıt konumu |",
            "|---|---|---|---|",
        ]
        for row in rows:
            source = f"{row['authors']} ({row['year']}) [[@{row['citekey']}]]"
            summary = (row["summary"] or "—").replace("|", "\\|").replace("\n", " ")
            pages = sorted({item["page"] for item in row["evidence"] if item.get("page")})
            location = ", ".join(f"s. {page}" for page in pages) or "—"
            title = row["title"].replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {source} | {title} | {summary} | {location} |")
        if not rows:
            lines.append("| — | Kasa içinde listelenecek kaynak yok. | — | — |")
        return "\n".join(lines)


literature_matrix_agent = LiteratureMatrixAgent()
