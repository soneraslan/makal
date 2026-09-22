"""Hakem düzeltmeleri için proje içi, onay bekleyen değişiklik önizlemeleri."""
import hashlib
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from backend.projects.project_store import project_store


def text_digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class ReviewPreviewStore:
    """Önizleme metnini taslağa yazmadan, açık kabul anına kadar saklar."""

    def __init__(self):
        self._lock = threading.RLock()

    def path(self, project_id: str) -> str:
        return project_store.sub_path(project_id, "reviews", "previews.json")

    def _load(self, project_id: str) -> List[Dict]:
        try:
            with open(self.path(project_id), "r", encoding="utf-8") as file:
                entries = json.load(file)
            return entries if isinstance(entries, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, project_id: str, entries: List[Dict]) -> None:
        path = self.path(project_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(path), delete=False) as file:
                temporary = file.name
                json.dump(entries[-20:], file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            if temporary and os.path.isfile(temporary):
                os.unlink(temporary)

    def create(self, project_id: str, base_text: str, candidate: str, details: Dict) -> Dict:
        entry = {
            "preview_id": uuid.uuid4().hex,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "base_digest": text_digest(base_text),
            "candidate": candidate,
            "status": "pending",
            "applied": details.get("applied", []),
            "skipped": details.get("skipped", []),
            "warnings": details.get("warnings", []),
            "item_ids": [item.get("id") for item in details.get("items", []) if item.get("id")],
        }
        with self._lock:
            entries = self._load(project_id)
            entries.append(entry)
            self._save(project_id, entries)
        return dict(entry)

    def get_pending(self, project_id: str, preview_id: str, base_text: str) -> Optional[Dict]:
        with self._lock:
            for entry in reversed(self._load(project_id)):
                if entry.get("preview_id") == preview_id and entry.get("status") == "pending":
                    return dict(entry) if entry.get("base_digest") == text_digest(base_text) else None
        return None

    def mark_applied(self, project_id: str, preview_id: str) -> None:
        with self._lock:
            entries = self._load(project_id)
            for entry in entries:
                if entry.get("preview_id") == preview_id:
                    entry["status"] = "applied"
                    entry["applied_at"] = datetime.now().isoformat(timespec="seconds")
                    break
            self._save(project_id, entries)


review_preview_store = ReviewPreviewStore()
