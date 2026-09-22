"""
Dışa Aktarma - Makaleyi MD / DOCX / LaTeX / BibTeX biçimlerinde yazar.

Atıf jetonları (`[[@CiteKey]]`) dışa aktarma sırasında seçilen dergi
formatına çevrilir ve kaynakça yalnızca kasadaki referanslardan üretilir.
"""
import os
import re
from typing import Dict, List, Optional

from backend.citations.reference_store import to_bibtex
from backend.citations.styles import resolve_citations
from backend.projects.project_store import project_store

LATEX_ESCAPES = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
    "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def latex_escape(text: str) -> str:
    """LaTeX özel karakterlerini kaçışlar."""
    return "".join(LATEX_ESCAPES.get(ch, ch) for ch in (text or ""))


def build_references_section(
    refs: List[Dict],
    style_key: str,
    index_map: Optional[Dict[str, int]] = None,
    only_keys: Optional[List[str]] = None,
    heading: str = "Kaynakça",
) -> str:
    """Seçilen stile göre kaynakça bölümünü düz metin olarak üretir."""
    from backend.citations.styles import format_bibliography

    body = format_bibliography(style_key, refs or [], index_map, only_keys)
    if not body.strip():
        return ""
    return f"## {heading}\n\n{body}\n"


def to_markdown(
    title: str,
    body: str,
    refs: Optional[List[Dict]] = None,
    style_key: str = "ieee",
    include_bibliography: bool = True,
) -> str:
    """
    Makaleyi Markdown olarak üretir; atıfları seçilen stile çevirir ve
    kaynakçayı ekler.
    """
    resolved = resolve_citations(body or "", style_key, refs or [])
    parts = [f"# {title}\n"] if title else []
    parts.append(resolved["body"].strip())

    if include_bibliography and resolved["bibliography"].strip():
        parts.append("## Kaynakça\n\n" + resolved["bibliography"])

    if resolved.get("unknown_citekeys"):
        parts.append(
            "> ⚠️ Eşleşmeyen atıf anahtarları: "
            + ", ".join(resolved["unknown_citekeys"])
        )
    return "\n\n".join(p for p in parts if p.strip()) + "\n"


def to_bibtex_file(refs: List[Dict]) -> str:
    """Kasadaki referansları BibTeX metnine çevirir."""
    return to_bibtex(refs or [])


def _latex_cite_replacer(refs: List[Dict]):
    """`[[@Key]]` jetonlarını \\cite{Key} biçimine çeviren fonksiyon üretir."""
    valid = {r.get("citekey") for r in (refs or []) if r.get("citekey")}

    def _sub(match: "re.Match") -> str:
        key = match.group(1)
        return f"\\cite{{{key}}}" if key in valid else match.group(0)

    return _sub


def to_latex(
    title: str,
    body: str,
    refs: Optional[List[Dict]] = None,
    style_key: str = "ieee",
    author: str = "",
) -> str:
    """
    Makaleyi LaTeX (article) biçimine çevirir.
    Başlıklar \\section, atıflar \\cite, kaynakça \\begin{thebibliography} olur.
    """
    from backend.citations.styles import is_numbered

    refs = refs or []
    numbered = is_numbered(style_key)

    text = re.sub(r"\[\[@([^\]]+)\]\]", _latex_cite_replacer(refs), body or "")

    lines: List[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            lines.append("")
            continue
        if line.startswith("### "):
            lines.append(f"\\subsection{{{latex_escape(line[4:].strip())}}}")
        elif line.startswith("## "):
            lines.append(f"\\section{{{latex_escape(line[3:].strip())}}}")
        elif line.startswith("# "):
            lines.append(f"\\section*{{{latex_escape(line[2:].strip())}}}")
        elif line.strip().startswith("- "):
            lines.append(f"  \\item {latex_escape(line.strip()[2:])}")
        else:
            lines.append(latex_escape(line))

    header = [
        "\\documentclass[11pt]{article}",
        "\\usepackage[utf8]{inputenc}",
        "\\usepackage[T1]{fontenc}",
        "\\usepackage{graphicx}",
        "\\usepackage{booktabs}",
        f"\\title{{{latex_escape(title)}}}",
        f"\\author{{{latex_escape(author) if author else ''}}}",
        "\\begin{document}",
        "\\maketitle",
        "",
    ]

    footer: List[str] = []
    if refs:
        footer.append("\\begin{thebibliography}{99}")
        for i, ref in enumerate(refs, 1):
            label = str(i) if numbered else (ref.get("citekey") or str(i))
            footer.append(f"\\bibitem{{{ref.get('citekey', label)}}} {latex_escape(_plain_bib(ref, style_key))}")
        footer.append("\\end{thebibliography}")
    footer.append("\\end{document}")

    return "\n".join(header + lines + [""] + footer) + "\n"


def _plain_bib(ref: Dict, style_key: str) -> str:
    """Kaynakça girdisini stil formatında düz metin olarak üretir."""
    from backend.citations.styles import bibliography_entries

    entries = bibliography_entries(style_key, [ref], None, None)
    text = entries[0]["text"] if entries else (ref.get("title") or "")
    return re.sub(r"^\[?\d+\]?[\.\)]?\s*", "", text)


def to_docx(
    title: str,
    body: str,
    refs: Optional[List[Dict]] = None,
    style_key: str = "ieee",
    path: str = "",
) -> str:
    """
    Makaleyi Word (.docx) belgesi olarak yazar.
    python-docx kurulu değilse hata yükseltir.
    """
    from docx import Document

    resolved = resolve_citations(body or "", style_key, refs or [])
    document = Document()

    if title:
        document.add_heading(title, level=0)

    for raw in resolved["body"].splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith("### "):
            document.add_heading(line[4:].strip(), level=3)
        elif line.startswith("## "):
            document.add_heading(line[3:].strip(), level=2)
        elif line.startswith("# "):
            document.add_heading(line[2:].strip(), level=1)
        elif line.strip().startswith("- "):
            document.add_paragraph(line.strip()[2:], style="List Bullet")
        else:
            document.add_paragraph(line)

    if resolved["bibliography"].strip():
        document.add_heading("Kaynakça", level=1)
        for entry in resolved["entries"]:
            document.add_paragraph(entry["text"])

    os.makedirs(os.path.dirname(path), exist_ok=True)
    document.save(path)
    return path


def export_project(
    project_id: str,
    draft_text: str,
    fmt: str = "md",
    style_key: Optional[str] = None,
    title: Optional[str] = None,
    refs: Optional[List[Dict]] = None,
    store=None,
) -> Dict:
    """
    Makaleyi kasanın exports/ klasörüne yazar.

    Returns:
        {"format", "filename", "rel_path", "path", "size", "unknown_citekeys"}
    """
    from backend.citations.reference_store import ReferenceStore

    store = store or project_store
    refs_store = ReferenceStore(store=store)

    fmt = (fmt or "md").lower().lstrip(".")
    meta = store.get_project(project_id)
    title = title or meta.get("title") or "Makale"
    style_key = style_key or meta.get("citation_style") or "ieee"
    refs = refs if refs is not None else refs_store.load(project_id)

    exports_dir = store.sub_path(project_id, "exports")
    os.makedirs(exports_dir, exist_ok=True)

    unknown: List[str] = []

    if fmt in ("md", "markdown"):
        resolved = resolve_citations(draft_text or "", style_key, refs)
        unknown = resolved.get("unknown_citekeys", [])
        content = to_markdown(title, draft_text or "", refs, style_key)
        filename = "paper.md"
        with open(os.path.join(exports_dir, filename), "w", encoding="utf-8") as f:
            f.write(content)

    elif fmt in ("bib", "bibtex"):
        content = to_bibtex_file(refs)
        filename = "references.bib"
        with open(os.path.join(exports_dir, filename), "w", encoding="utf-8") as f:
            f.write(content)

    elif fmt in ("tex", "latex"):
        content = to_latex(title, draft_text or "", refs, style_key)
        filename = "paper.tex"
        with open(os.path.join(exports_dir, filename), "w", encoding="utf-8") as f:
            f.write(content)

    elif fmt in ("docx", "word"):
        filename = "paper.docx"
        to_docx(title, draft_text or "", refs, style_key,
                path=os.path.join(exports_dir, filename))

    elif fmt == "json":
        import json

        filename = "paper.json"
        with open(os.path.join(exports_dir, filename), "w", encoding="utf-8") as f:
            json.dump({
                "title": title,
                "style": style_key,
                "body": draft_text or "",
                "references": refs,
            }, f, ensure_ascii=False, indent=2)

    else:
        raise ValueError(f"Desteklenmeyen dışa aktarma biçimi: {fmt}")

    full_path = os.path.join(exports_dir, filename)
    return {
        "format": fmt,
        "filename": filename,
        "rel_path": f"exports/{filename}",
        "path": full_path,
        "size": os.path.getsize(full_path),
        "unknown_citekeys": unknown,
    }
