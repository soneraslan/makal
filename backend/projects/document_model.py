"""Markdown taslakların geriye uyumlu, blok kimlikli belge yan kaydı.

`draft.md` dışa aktarma ve kullanıcı erişimi için kanonik metin olmaya devam
eder. Bu modül aynı içeriği `drafts/document.json` içinde bloklara ayırır;
blok kimlikleri düzenleme araçlarının güvenli hedef seçebilmesi içindir.
"""
import hashlib
import json
import os
import re
import tempfile
from typing import Dict, List, Optional

from backend.projects.project_store import project_store


SCHEMA_VERSION = 1
_HEADING = re.compile(r"^#{1,6}\s+.+$")
_TABLE = re.compile(r"^\s*\|.+\|\s*$")
_LIST = re.compile(r"^\s*(?:[-*]\s+|\d+[.)]\s+).+$")
_EQUATION = re.compile(r"^\s*\\\[.*?\\\]\s*$")
_IMAGE = re.compile(r"^!\[[^\]]*\]\([^\s)]+\)$")
_QUOTE = re.compile(r"^\s*>\s?.*$")
_CODE_FENCE = re.compile(r"^\s*```[^`]*\s*$")
_RULE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")


def _block_type(line: str) -> str:
    if _HEADING.match(line):
        return "heading"
    if _TABLE.match(line):
        return "table"
    if _LIST.match(line):
        return "list"
    if _EQUATION.match(line):
        return "equation"
    if _IMAGE.match(line):
        return "image"
    if _QUOTE.match(line):
        return "quote"
    if _CODE_FENCE.match(line):
        return "code"
    if _RULE.match(line):
        return "rule"
    return "paragraph"


def parse_markdown_blocks(content: str) -> List[Dict]:
    """Uygulamanın desteklediği Markdown öğelerini sıralı bloklara ayırır."""
    lines = (content or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks, buffer, active_type = [], [], None
    code_lines = None

    def flush():
        nonlocal buffer, active_type
        if buffer:
            blocks.append({"type": active_type or "paragraph", "content": "\n".join(buffer).strip()})
        buffer, active_type = [], None

    for line in lines:
        if code_lines is not None:
            code_lines.append(line.rstrip())
            if _CODE_FENCE.match(line) and len(code_lines) > 1:
                blocks.append({"type": "code", "content": "\n".join(code_lines).strip()})
                code_lines = None
            continue

        kind = _block_type(line)
        if not line.strip():
            flush()
            continue
        if kind == "code":
            flush()
            code_lines = [line.rstrip()]
            continue
        if kind in {"heading", "equation", "image"}:
            flush()
            blocks.append({"type": kind, "content": line.strip()})
            continue
        if kind == "rule":
            flush()
            blocks.append({"type": "rule", "content": line.strip()})
            continue
        if kind in {"table", "list", "quote"}:
            if active_type not in {None, kind}:
                flush()
            active_type = kind
            buffer.append(line.rstrip())
            continue
        if active_type in {"table", "list", "quote"}:
            flush()
        active_type = "paragraph"
        buffer.append(line.rstrip())
    flush()
    if code_lines is not None:
        # Yarım kalmış fenced-code bloğu da veri kaybetmeden tek blok kalır.
        blocks.append({"type": "code", "content": "\n".join(code_lines).strip()})
    return blocks


def _stable_new_id(project_id: str, block: Dict, ordinal: int) -> str:
    seed = f"{project_id}|{block['type']}|{block['content']}|{ordinal}".encode("utf-8")
    return "blk_" + hashlib.sha256(seed).hexdigest()[:16]


def reconcile_blocks(project_id: str, content: str, previous: Optional[Dict] = None) -> Dict:
    """Yeni Markdown bloklarına önceki modeldeki kimlikleri mümkünse taşır.

    Önce aynı tip/içerik eşleşir; değişen bir blokta kalan en yakın aynı türdeki
    blok seçilir. Yan kayıt kaybolursa deterministik yeni kimlikler oluşturulur.
    """
    parsed = parse_markdown_blocks(content)
    old = (previous or {}).get("blocks") or []
    available = [item for item in old if isinstance(item, dict) and item.get("id")]
    used = set()
    result = []

    for index, block in enumerate(parsed):
        exact = [
            candidate for candidate in available
            if candidate["id"] not in used
            and candidate.get("type") == block["type"]
            and candidate.get("content") == block["content"]
        ]
        candidate = min(exact, key=lambda item: abs(int(item.get("position", index)) - index)) if exact else None
        if candidate:
            block_id = candidate["id"]
            used.add(block_id)
        else:
            nearby = [
                item for item in available
                if item["id"] not in used and item.get("type") == block["type"]
            ]
            candidate = min(nearby, key=lambda item: abs(int(item.get("position", index)) - index)) if nearby else None
            if candidate:
                block_id = candidate["id"]
                used.add(block_id)
            else:
                block_id = _stable_new_id(project_id, block, index)
        result.append({**block, "id": block_id, "position": index})

    return {"schema_version": SCHEMA_VERSION, "blocks": result}


class DocumentModelStore:
    def path(self, project_id: str) -> str:
        return project_store.sub_path(project_id, "drafts", "document.json")

    def load(self, project_id: str) -> Optional[Dict]:
        try:
            with open(self.path(project_id), "r", encoding="utf-8") as file:
                model = json.load(file)
            if model.get("schema_version") == SCHEMA_VERSION and isinstance(model.get("blocks"), list):
                return model
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
        return None

    def sync(self, project_id: str, content: str) -> Dict:
        model = reconcile_blocks(project_id, content, self.load(project_id))
        path = self.path(project_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(path), delete=False) as file:
                temporary = file.name
                json.dump(model, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            if temporary and os.path.isfile(temporary):
                os.unlink(temporary)
        return model

    def get_or_build(self, project_id: str, content: str) -> Dict:
        model = self.load(project_id)
        parsed_content = "\n\n".join(block["content"] for block in (model or {}).get("blocks") or [])
        if not model or parsed_content != (content or "").strip():
            return self.sync(project_id, content)
        return model

    def replace_block(self, project_id: str, content: str, block_id: str, replacement: str) -> Dict:
        model = self.get_or_build(project_id, content)
        blocks = list(model["blocks"])
        match = next((index for index, block in enumerate(blocks) if block["id"] == block_id), None)
        if match is None:
            raise KeyError(block_id)
        replacement = (replacement or "").strip()
        if not replacement:
            raise ValueError("Blok içeriği boş olamaz.")
        parsed = parse_markdown_blocks(replacement)
        if len(parsed) != 1 or parsed[0]["type"] != blocks[match]["type"]:
            raise ValueError(
                "Blok güncellemesi aynı türde tek bir Markdown bloğu içermelidir; "
                "blok ekleme/silme için tam taslak kaydını kullanın."
            )
        blocks[match] = {**blocks[match], "content": replacement}
        text = "\n\n".join(block["content"] for block in blocks)
        return {"content": text, "block": blocks[match]}

    def remove_block(self, project_id: str, content: str, block_id: str) -> Dict:
        """Kimliği verilen bloğu kaldırır; kalan blokların kimlikleri korunur."""
        model = self.get_or_build(project_id, content)
        blocks = list(model["blocks"])
        match = next((index for index, block in enumerate(blocks) if block["id"] == block_id), None)
        if match is None:
            raise KeyError(block_id)
        removed = blocks.pop(match)
        return {"content": "\n\n".join(block["content"] for block in blocks), "block": removed}

    def move_block(self, project_id: str, content: str, block_id: str, direction: str) -> Dict:
        """Bir bloğu komşusuyla yer değiştirir; belge sınırında işlem yapmaz."""
        if direction not in {"up", "down"}:
            raise ValueError("Taşıma yönü up veya down olmalıdır.")
        model = self.get_or_build(project_id, content)
        blocks = list(model["blocks"])
        match = next((index for index, block in enumerate(blocks) if block["id"] == block_id), None)
        if match is None:
            raise KeyError(block_id)
        target = match - 1 if direction == "up" else match + 1
        if target < 0 or target >= len(blocks):
            raise ValueError("Blok belge sınırında olduğu için taşınamaz.")
        blocks[match], blocks[target] = blocks[target], blocks[match]
        return {"content": "\n\n".join(block["content"] for block in blocks), "block": blocks[target]}


document_model_store = DocumentModelStore()
