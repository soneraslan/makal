"""
Kasa (Vault) Yöneticisi - Obsidian uyumlu Markdown kasası üretimi.

Amaç: Onlarca/yüzlerce PDF'i doğrudan vektörlemek yerine, her kaynak için
tek bir yapılandırılmış MD notu üretmek. RAG yalnızca bu notlardan
beslenir; böylece hem hafıza kullanımı düşer hem de atıf/sayfa bilgisi
kaynağa bağlı kalır. Kasa klasörü Obsidian ile doğrudan açılabilir.
"""
import json
import os
import re
from datetime import date
from typing import Dict, List, Optional

from config import settings
from backend.projects.project_store import project_store

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)

# Cümle bölme: kısaltmalardan sonra bölünmez (p. 345, vol. 12, Fig. 3, vb.).
SENTENCE_SPLIT_RE = re.compile(
    r"(?<!p\.)(?<!pp\.)(?<!s\.)(?<!vol\.)(?<!no\.)(?<!Fig\.)(?<!Eq\.)"
    r"(?<!al\.)(?<!vs\.)(?<!vb\.)(?<!bkz\.)"
    r"(?<=[.!?;])\s+"
)


# ─── YAML Frontmatter Yardımcıları ─────────────────────────────────────
def _yaml_value(value) -> str:
    """Frontmatter değerini güvenli biçimde yazar."""
    if isinstance(value, (list, tuple)):
        items = ", ".join(json.dumps(str(v), ensure_ascii=False) for v in value)
        return f"[{items}]"
    if value is None or value == "":
        return '""'
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(str(value), ensure_ascii=False)


def build_frontmatter(meta: Dict) -> str:
    """Sözlükten YAML frontmatter bloğu üretir."""
    lines = ["---"]
    for key, value in meta.items():
        lines.append(f"{key}: {_yaml_value(value)}")
    lines.append("---")
    return "\n".join(lines)


def parse_frontmatter(text: str) -> Dict:
    """MD metninden frontmatter alanlarını okur."""
    match = FRONTMATTER_RE.match(text or "")
    if not match:
        return {}

    meta: Dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, raw = line.partition(":")
        key, raw = key.strip(), raw.strip()
        if raw.startswith("[") and raw.endswith("]"):
            inner = raw[1:-1].strip()
            if not inner:
                meta[key] = []
            else:
                try:
                    parsed = json.loads(raw)
                    meta[key] = parsed if isinstance(parsed, list) else [str(parsed)]
                except Exception:
                    # JSON çözümlenemezse virgülden bölerek dene
                    meta[key] = [
                        p.strip().strip('"').strip("'")
                        for p in inner.split(",") if p.strip()
                    ]
        else:
            value = raw.strip('"').strip("'")
            meta[key] = "" if value in ("", "null") else value
    return meta


def strip_frontmatter(text: str) -> str:
    """Frontmatter'i metinden ayıklar."""
    return FRONTMATTER_RE.sub("", text or "").lstrip("\n")


def _author_names(ref: Dict, limit: int = 8) -> List[str]:
    """Frontmatter için yazar listesi ('Krizan, D.' biçiminde)."""
    out = []
    for a in (ref.get("authors") or [])[:limit]:
        if isinstance(a, dict):
            family, given = a.get("family", ""), a.get("given", "")
            out.append(f"{family}, {given}".strip().rstrip(",") if given else family)
        else:
            out.append(str(a))
    return out


def _quotes_block(quotes: Optional[List[Dict]]) -> str:
    """Sayfa numaralı doğrudan alıntılar bloğu üretir."""
    if not quotes:
        return "## Doğrudan Alıntılar\n\n- (Henüz alıntı eklenmedi)\n"
    lines = ["## Doğrudan Alıntılar", ""]
    for q in quotes:
        if isinstance(q, dict):
            text = (q.get("text") or "").strip()
            page = str(q.get("page") or "").strip()
            locator = f" (p. {page})" if page else ""
            lines.append(f"> {text}{locator}")
            if q.get("note"):
                lines.append(f">\n> **Not:** {q['note']}")
        else:
            lines.append(f"> {str(q).strip()}")
        lines.append("")
    return "\n".join(lines)


def extract_abstract(full_text: str, max_chars: int = 1600) -> str:
    """
    Belge metninden özet (abstract) bloğunu çıkarır.
    'Abstract' ile 'Keywords/Introduction' arasındaki bölümü alır.
    """
    text = (full_text or "").replace("\r", "")
    match = re.search(
        r"\b(?:abstract|özet)\b\s*[:\-–]?\s*([\s\S]{80,%d}?)(?:\n\s*(?:keywords?|anahtar\s*kelimeler|1\.\s*introduction|introduction|giriş)\b|\Z)"
        % max_chars,
        text, re.I,
    )
    if match:
        return " ".join(match.group(1).split())[:max_chars]

    # Yedek: başlıktan sonraki ilk anlamlı paragraf
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text[:6000]) if len(p.strip()) > 120]
    return paragraphs[0][:max_chars] if paragraphs else ""


class VaultManager:
    """Kasa içindeki Obsidian uyumlu Markdown notlarını yönetir."""

    def __init__(self, store=None):
        self.store = store or project_store

    # ─── Yol Yardımcıları ─────────────────────────────────────────────
    def vault_dir(self, project_id: str) -> str:
        return self.store.sub_path(project_id, "vault")

    def source_note_rel(self, citekey: str) -> str:
        return f"sources/{self._safe_name(citekey)}.md"

    def concept_note_rel(self, name: str) -> str:
        return f"concepts/{self._safe_name(name)}.md"

    def _safe_name(self, name: str) -> str:
        """Dosya adı için güvenli hale getirir (Obsidian uyumlu)."""
        clean = re.sub(r'[\\/:*?"<>|]+', "-", (name or "not").strip())
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean[:80] or "not"

    def note_path(self, project_id: str, rel_path: str) -> str:
        """Kasa dışına çıkmayı engelleyerek mutlak yol üretir."""
        vault = os.path.abspath(self.vault_dir(project_id))
        target = os.path.abspath(os.path.join(vault, rel_path))
        if not target.startswith(vault):
            raise ValueError("Kasa dışı yol erişimi reddedildi.")
        return target

    # ─── Not İçeriği Üretimi ────────────────────────────────────────
    def build_note_markdown(
        self,
        ref: Dict,
        summary: str = "",
        method_notes: Optional[List[str]] = None,
        key_findings: Optional[List[str]] = None,
        quotes: Optional[List[Dict]] = None,
        tags: Optional[List[str]] = None,
        related: Optional[List[str]] = None,
        user_notes: str = "",
        source_file: str = "",
        pages: str = "",
    ) -> str:
        """Bir kaynak için tam MD notunu (frontmatter + gövde) üretir."""
        citekey = ref.get("citekey") or "kaynak"
        meta = {
            "citekey": citekey,
            "title": ref.get("title", ""),
            "authors": _author_names(ref),
            "year": str(ref.get("year") or ""),
            "journal": ref.get("journal", ""),
            "volume": str(ref.get("volume") or ""),
            "issue": str(ref.get("issue") or ""),
            "pages": str(ref.get("pages") or pages or ""),
            "doi": ref.get("doi", ""),
            "type": ref.get("type", "journal-article"),
            "tags": tags or [],
            "source_file": source_file or ref.get("source_file", ""),
            "added": date.today().isoformat(),
        }

        def bullets(items: Optional[List[str]]) -> str:
            if not items:
                return "- (Henüz doldurulmadı)"
            return "\n".join(f"- {str(i).strip()}" for i in items if str(i).strip())

        related_links = " · ".join(f"[[{r}]]" for r in (related or [])) or "-"

        body = f"""# {ref.get('title') or citekey}

**Etiketler:** {', '.join(f'#{t}' for t in (tags or [])) or '-'}

**TL;DR:** {summary.strip() or '(Henüz özet çıkarılmadı)'}

## Yöntem
{bullets(method_notes)}

## Ana Bulgular
{bullets(key_findings)}

{_quotes_block(quotes)}
## Benim Notlarım

{user_notes.strip() or '- (Yazara ait notlar buraya)'}

## İlgili
{related_links}
"""
        return f"{build_frontmatter(meta)}\n\n{body}"

    # ─── Not Yazma / Okuma ────────────────────────────────────────────
    def write_note(self, project_id: str, rel_path: str, content: str) -> str:
        """Notu kasaya yazar ve kasa göreli yolunu döndürür."""
        path = self.note_path(project_id, rel_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return rel_path

    def write_source_note(self, project_id: str, ref: Dict, **kwargs) -> str:
        """Kaynak notunu üretip yazar."""
        content = self.build_note_markdown(ref, **kwargs)
        return self.write_note(project_id, self.source_note_rel(ref.get("citekey", "kaynak")), content)

    def write_note_from_document(
        self,
        project_id: str,
        ref: Dict,
        doc: Optional[Dict] = None,
        tags: Optional[List[str]] = None,
        max_body_chars: int = 12000,
    ) -> Dict:
        """
        Yüklenen belgeden kaynak notu üretir.

        TL;DR ve 'Özet' bölümü belgenin abstract metninden doldurulur;
        ayrıca belge gövdesinin sınırlı bir kısmı nota eklenir. Bu sayede
        RAG, ham PDF yerine bu nottan beslenir (daha az bellek, daha temiz
        parçalar). İçerik `max_body_chars` ile sınırlanır.
        """
        full_text = ((doc or {}).get("full_text") or "").replace("\r", "")
        abstract = extract_abstract(full_text)
        body = " ".join(full_text.split())[:max_body_chars]

        tldr = abstract[:400] if abstract else ""
        key_findings = [
            f"{ref.get('journal') or 'Kaynak'}, {ref.get('year') or 't.y.'}"
            + (f", s. {ref.get('pages')}" if ref.get("pages") else "")
        ]

        content = self.build_note_markdown(
            ref,
            summary=tldr,
            method_notes=[f"Künye: {ref.get('authors') or 'yazar bilgisi yok'} - {ref.get('journal', '')}"],
            key_findings=key_findings,
            quotes=None,
            tags=tags or [],
            related=[],
            user_notes="",
            source_file=ref.get("source_file", ""),
        )

        # Belge içeriğini ayrı bölüm olarak ekle (retrieval için)
        if body:
            content += (
                "\n## Kaynak Metni (otomatik)\n\n"
                f"> Bu bölüm yüklenen dosyadan otomatik çıkarılmıştır; "
                f"alıntı yaparken kaynak sayfa numarasını doğrulayın.\n\n{body}\n"
            )

        rel = self.write_note(project_id, self.source_note_rel(ref.get("citekey", "kaynak")), content)
        return {
            "note_path": rel,
            "abstract": abstract,
            "body_chars": len(body),
            "characters": len(content),
        }

    def read_note(self, project_id: str, rel_path: str) -> str:
        """Kasadan bir notu okur."""
        path = self.note_path(project_id, rel_path)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Not bulunamadı: {rel_path}")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def delete_note(self, project_id: str, rel_path: str) -> bool:
        """Notu siler."""
        path = self.note_path(project_id, rel_path)
        if not os.path.isfile(path):
            return False
        os.remove(path)
        return True

    # ─── Kasa Gezintisi ve İndeks ─────────────────────────────────────
    def list_tree(self, project_id: str) -> List[Dict]:
        """
        Kasayı ağaç olarak listeler (Obsidian dosya gezgini benzeri).
        .obsidian klasörü gizlenir.
        """
        root = self.vault_dir(project_id)

        def walk(path: str, rel: str) -> List[Dict]:
            items: List[Dict] = []
            if not os.path.isdir(path):
                return items
            for name in sorted(os.listdir(path)):
                if name == ".obsidian":
                    continue
                full = os.path.join(path, name)
                rel_child = f"{rel}/{name}" if rel else name
                if os.path.isdir(full):
                    items.append({
                        "name": name, "path": rel_child, "type": "folder",
                        "children": walk(full, rel_child),
                    })
                else:
                    items.append({
                        "name": name, "path": rel_child, "type": "note",
                        "size": os.path.getsize(full),
                    })
            return items

        return walk(root, "")

    def read_all_source_notes(self, project_id: str) -> List[Dict]:
        """Tüm kaynak notlarını (frontmatter + gövde) okur."""
        notes: List[Dict] = []
        notes_dir = os.path.join(self.vault_dir(project_id), "sources")
        if not os.path.isdir(notes_dir):
            return notes
        for name in sorted(os.listdir(notes_dir)):
            if not name.lower().endswith(".md"):
                continue
            rel = f"sources/{name}"
            try:
                content = self.read_note(project_id, rel)
            except Exception:
                continue
            notes.append({
                "path": rel,
                "name": name,
                "frontmatter": parse_frontmatter(content),
                "body": strip_frontmatter(content),
                "content": content,
            })
        return notes

    def rebuild_index(self, project_id: str, refs: Optional[List[Dict]] = None) -> str:
        """
        '00 Index.md' dosyasını (MOC - Map of Content) yeniden üretir.
        Kullanıcı Obsidian'da kasanın giriş noktası olarak kullanır.
        """
        notes = self.read_all_source_notes(project_id)
        tags: Dict[str, int] = {}
        lines = ["# 00 Index — Kasa İçindekiler", ""]

        try:
            meta = self.store.get_project(project_id)
            lines += [f"**Makale:** {meta.get('title', '')}",
                      f"**Referans formatı:** `{meta.get('citation_style', '')}`",
                      f"**Kaynak notu sayısı:** {len(notes)}", ""]
        except Exception:
            pass

        lines.append("## Kaynak Notları")
        lines.append("")
        for note in notes:
            fm = note["frontmatter"]
            citekey = fm.get("citekey") or note["name"].replace(".md", "")
            year = fm.get("year") or "t.y."
            journal = fm.get("journal") or ""
            title = fm.get("title") or citekey
            note_tags = fm.get("tags") if isinstance(fm.get("tags"), list) else []
            for t in note_tags:
                tags[t] = tags.get(t, 0) + 1
            suffix = f" — *{journal}*" if journal else ""
            lines.append(f"- [[{citekey}]] ({year}) {title}{suffix}")

        if not notes:
            lines.append("- (Kasa henüz boş: kaynak yükleyip not üretin)")

        lines += ["", "## Temalar (Etiketler)", ""]
        if tags:
            lines += [
                f"- #{tag} ({count} kaynak)" for tag, count in
                sorted(tags.items(), key=lambda kv: (-kv[1], kv[0]))
            ]
        else:
            lines.append("- (Etiket yok)")

        lines += ["", "## Kavram Notları", ""]
        concepts_dir = os.path.join(self.vault_dir(project_id), "concepts")
        concept_names = [
            n[:-3] for n in sorted(os.listdir(concepts_dir))
            if n.lower().endswith(".md")
        ] if os.path.isdir(concepts_dir) else []
        lines += [f"- [[{c}]]" for c in concept_names] or ["- (Kavram notu yok)"]

        content = build_frontmatter({
            "type": "index", "citekey": "00 Index",
            "sources": len(notes), "added": date.today().isoformat(),
        }) + "\n\n" + "\n".join(lines) + "\n"

        self.write_note(project_id, "00 Index.md", content)
        return "00 Index.md"

    # ─── Kavram (Sentez) Notları ──────────────────────────────────────
    def write_concept_note(
        self,
        project_id: str,
        name: str,
        summary: str = "",
        points: Optional[List[str]] = None,
        sources: Optional[List[str]] = None,
        user_notes: str = "",
    ) -> str:
        """Tema/kavram notu üretir (örn. 'Kalıntı Östenit Kararlılığı')."""
        content = build_frontmatter({
            "citekey": name, "type": "concept",
            "tags": ["kavram"], "added": date.today().isoformat(),
        }) + "\n\n" + f"""# {name}

**Özet:** {summary.strip() or '(Bu tema için sentez özeti)'}

## Sentez
{chr(10).join(f'- {p}' for p in (points or [])) or '- (Sentez maddeleri)'}

## Bu Tema Üzerine Çalışan Kaynaklar
{' · '.join(f'[[{s}]]' for s in (sources or [])) or '-'}

## Benim Notlarım

{user_notes.strip() or '-'}
"""
        return self.write_note(project_id, self.concept_note_rel(name), content)

    # ─── Not Parçalama (RAG için) ─────────────────────────────────────
    def split_sections(self, content: str) -> List[Dict]:
        """MD gövdesini '## ' başlıklarına göre bölümlere ayırır."""
        body = strip_frontmatter(content)
        sections: List[Dict] = []
        heading = "Giriş"
        buffer: List[str] = []

        def flush() -> None:
            text = "\n".join(buffer).strip()
            if text:
                sections.append({"heading": heading, "text": text})

        for line in body.splitlines():
            if line.startswith("## "):
                flush()
                heading = line[3:].strip()
                buffer = []
            else:
                buffer.append(line)
        flush()
        return sections

    def _page_from_text(self, text: str) -> str:
        """Metindeki '(p. 345)' benzeri sayfa işaretini bulur."""
        match = re.search(r"\(\s*p{1,2}\.\s*([\d\-–]+)\s*\)", text or "")
        return match.group(1) if match else ""

    def note_chunks(
        self,
        project_id: str,
        ref: Dict,
        content: Optional[str] = None,
        rel_path: Optional[str] = None,
    ) -> List[Dict]:
        """
        Kasa notunu küçük, atıf bilgisi taşıyan parçalara böler.
        Ham PDF yerine bu notlar vektörlendiği için bellek kullanımı düşük kalır.
        """
        if content is None:
            if not rel_path:
                rel_path = self.source_note_rel(ref.get("citekey", "kaynak"))
            content = self.read_note(project_id, rel_path)

        chunk_size = settings.VAULT_CHUNK_SIZE
        overlap = max(0, settings.VAULT_CHUNK_OVERLAP)
        authors = ", ".join(
            (a.get("family") if isinstance(a, dict) else str(a)) or ""
            for a in (ref.get("authors") or [])
        )

        base_meta = {
            "citekey": ref.get("citekey", ""),
            "title": ref.get("title", ""),
            "authors": authors,
            "year": str(ref.get("year") or ""),
            "journal": ref.get("journal", ""),
            "doi": ref.get("doi", ""),
            "doc_id": ref.get("citekey", ""),
            "note_path": rel_path or "",
            "source": "vault",
        }

        chunks: List[Dict] = []
        for section in self.split_sections(content):
            sentences = SENTENCE_SPLIT_RE.split(section["text"])
            section_page = self._page_from_text(section["text"])
            buffer = ""
            page = ""

            for sentence in sentences:
                page = self._page_from_text(sentence) or page
                if buffer and len(buffer) + len(sentence) > chunk_size:
                    chunks.append({
                        "text": buffer.strip(),
                        "metadata": {**base_meta, "section": section["heading"],
                                     "page": page or section_page,
                                     "chunk_index": len(chunks)},
                    })
                    buffer = buffer[-overlap:] if overlap else ""
                buffer = f"{buffer} {sentence}".strip()

            if buffer.strip():
                chunks.append({
                    "text": buffer.strip(),
                    "metadata": {**base_meta, "section": section["heading"],
                                 "page": page or section_page,
                                 "chunk_index": len(chunks)},
                })
        return chunks

    def context_index(self, project_id: str) -> List[Dict]:
        """
        Hafif 'ön aşama' indeksi: her not için citekey, başlık, yıl, etiket, TL;DR.
        Tüm kasa içeriğini belleğe almadan ilgili kaynakları seçmeyi sağlar.
        """
        index: List[Dict] = []
        for note in self.read_all_source_notes(project_id):
            fm = note["frontmatter"]
            match = re.search(r"\*\*TL;DR:\*\*\s*(.+)", note["body"])
            index.append({
                "citekey": fm.get("citekey") or note["name"].replace(".md", ""),
                "title": fm.get("title", ""),
                "year": fm.get("year", ""),
                "journal": fm.get("journal", ""),
                "tags": fm.get("tags") if isinstance(fm.get("tags"), list) else [],
                "summary": match.group(1).strip() if match else "",
                "note_path": note["path"],
            })
        return index

    def get_stats(self, project_id: str) -> Dict:
        """Kasa istatistikleri (not, kavram, etiket sayıları)."""
        notes = self.read_all_source_notes(project_id)
        concepts_dir = os.path.join(self.vault_dir(project_id), "concepts")
        concept_count = len([
            n for n in os.listdir(concepts_dir)
            if n.lower().endswith(".md")
        ]) if os.path.isdir(concepts_dir) else 0

        tags: Dict[str, int] = {}
        for note in notes:
            for tag in note["frontmatter"].get("tags", []) or []:
                tags[tag] = tags.get(tag, 0) + 1

        return {
            "notes": len(notes),
            "concepts": concept_count,
            "tags": tags,
            "vault_path": self.vault_dir(project_id),
        }


# Singleton
vault_manager = VaultManager()