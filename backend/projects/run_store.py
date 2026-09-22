"""Persistent, project-scoped history for article generation runs."""
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from backend.projects.project_store import project_store


class RunStore:
    """Stores bounded run metadata without persisting generated manuscript text."""

    def __init__(self):
        # HTTP isteği, kuyruk çalışanı ve iptal isteği aynı runs.json dosyasını
        # eşzamanlı güncelleyebilir. Atomik replace tek başına read-modify-write
        # yarışını engellemez.
        self._lock = threading.RLock()

    def path(self, project_id: str) -> str:
        return project_store.sub_path(project_id, "reviews", "runs.json")

    def load(self, project_id: str) -> List[Dict]:
        path = self.path(project_id)
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as file:
                data = json.load(file)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, project_id: str, runs: List[Dict]) -> None:
        path = self.path(project_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=os.path.dirname(path), delete=False
            ) as file:
                temporary = file.name
                json.dump(runs[-50:], file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def create(self, project_id: str, metadata: Optional[Dict] = None) -> Dict:
        run = {
            "run_id": uuid.uuid4().hex,
            "project_id": project_id,
            "status": "running",
            "started_at": datetime.now().isoformat(timespec="seconds"),
            **(metadata or {}),
        }
        with self._lock:
            runs = self.load(project_id)
            runs.append(run)
            self._save(project_id, runs)
        return run

    def update(self, project_id: str, run_id: str, **fields) -> Optional[Dict]:
        with self._lock:
            runs = self.load(project_id)
            updated = None
            for run in runs:
                if run.get("run_id") == run_id:
                    run.update(fields)
                    run["updated_at"] = datetime.now().isoformat(timespec="seconds")
                    updated = dict(run)
                    break
            if updated:
                self._save(project_id, runs)
            return updated

    def get(self, project_id: str, run_id: str) -> Optional[Dict]:
        """Bir çalıştırmayı proje sınırları içinde bulur."""
        with self._lock:
            for run in self.load(project_id):
                if run.get("run_id") == run_id:
                    return dict(run)
        return None

    def recover_incomplete(self) -> int:
        """Önceki süreçte yarım kalan işleri görünür bir son duruma getirir.

        İstek gövdelerini ve model yanıtlarını diske yazmadığımız için güvenli
        davranış otomatik tekrar çalıştırmak değil, işi ``interrupted`` olarak
        işaretleyip kullanıcının bilinçli biçimde yeniden başlatmasına izin
        vermektir.
        """
        recovered = 0
        for project in project_store.list_projects():
            project_id = project.get("id")
            if not project_id:
                continue
            with self._lock:
                runs = self.load(project_id)
                changed = False
                for run in runs:
                    if run.get("status") in {"queued", "running", "cancelling"}:
                        run.update({
                            "status": "interrupted",
                            "error": "Uygulama yeniden başlatıldığı için çalışma durduruldu.",
                            "finished_at": datetime.now().isoformat(timespec="seconds"),
                            "updated_at": datetime.now().isoformat(timespec="seconds"),
                        })
                        recovered += 1
                        changed = True
                if changed:
                    self._save(project_id, runs)
        return recovered

    def list(self, project_id: str) -> List[Dict]:
        return list(reversed(self.load(project_id)))


run_store = RunStore()
